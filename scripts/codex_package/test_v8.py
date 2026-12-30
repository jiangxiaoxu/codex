"""Exercise Cargo V8 selection in the package builder."""

import hashlib
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from codex_package.v8 import cargo_v8_env

GNU = "x86_64-unknown-linux-gnu"
MSVC = "x86_64-pc-windows-msvc"
ARM64 = "aarch64-pc-windows-msvc"
PAIR = {
    "RUSTY_V8_ARCHIVE": "/path with spaces/v8.a",
    "RUSTY_V8_SRC_BINDING_PATH": "/path with spaces/binding.rs",
}
PAIR_WITH_DIGEST = {**PAIR, "RUSTY_V8_ARCHIVE_SHA256": "f" * 64}


def windows_assets(target):
    return (
        f"rusty_v8_ptrcomp_sandbox_release_{target}.lib.gz",
        f"src_binding_ptrcomp_sandbox_release_{target}.rs",
    )


class V8PackageTest(unittest.TestCase):
    def test_native_and_explicit_inputs_bypass_default_selection(self):
        for override in ({"V8_FROM_SOURCE": "1"}, PAIR, PAIR_WITH_DIGEST):
            with (
                self.subTest(override=override),
                patch.dict(os.environ, override, clear=True),
                patch("codex_package.v8._windows_v8_env") as windows,
            ):
                self.assertEqual(cargo_v8_env(GNU), {})
                self.assertEqual(cargo_v8_env(MSVC), {})
                windows.assert_not_called()

    def test_non_windows_still_uses_bazel(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("build_cargo_v8.cargo_env", return_value=PAIR) as bazel,
        ):
            self.assertEqual(cargo_v8_env(GNU), PAIR)
            bazel.assert_called_once_with(GNU)

    def test_partial_override_or_skipped_archive_fails_before_build(self):
        for key in (
            "RUSTY_V8_ARCHIVE",
            "RUSTY_V8_SRC_BINDING_PATH",
            "RUSTY_V8_SKIP_DOWNLOAD",
        ):
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, key):
                with patch.dict(os.environ, {key: "1"}, clear=True):
                    cargo_v8_env(GNU)


class WindowsV8PackageTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "codex-rs").mkdir()
        (root / "codex-rs/Cargo.lock").write_text(
            '[[package]]\nname = "v8"\nversion = "1.2.3"\n'
        )
        self.cache = root / "rusty-v8-v1.2.3"
        self.assets = {}
        for target in (MSVC, ARM64):
            archive, binding = windows_assets(target)
            self.assets[archive] = b"lib"
            self.assets[binding] = b"binding"
        self.manifest = root / "rusty_v8_1_2_3.sha256"
        self.manifest.write_text(
            "".join(
                f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                for name, data in self.assets.items()
            )
        )
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch("rusty_v8_bazel.ROOT", root))
        self.enterContext(patch("rusty_v8_bazel.RUSTY_V8_CHECKSUMS_DIR", root))
        self.enterContext(
            patch("codex_package.dotslash.default_cache_root", return_value=root)
        )
        self.download = self.enterContext(
            patch("codex_package.dotslash.download_archive", side_effect=self.fetch)
        )

    def fetch(self, url, path):
        self.assertEqual(
            url,
            "https://github.com/openai/codex/releases/download/"
            f"rusty-v8-v1.2.3/{path.name}",
        )
        path.write_bytes(self.assets[path.name])

    def test_downloads_and_reuses_the_verified_pair_for_each_target(self):
        for target in (MSVC, ARM64):
            with self.subTest(target=target):
                self.download.reset_mock()
                archive, binding = (
                    self.cache / name for name in windows_assets(target)
                )
                expected = {
                    "RUSTY_V8_ARCHIVE": str(archive),
                    "RUSTY_V8_ARCHIVE_SHA256": hashlib.sha256(b"lib").hexdigest(),
                    "RUSTY_V8_SRC_BINDING_PATH": str(binding),
                }
                self.assertEqual(cargo_v8_env(target), expected)
                self.assertEqual(cargo_v8_env(target), expected)
                self.assertEqual(self.download.call_count, 2)
                self.assertEqual(dict(os.environ), {})
                for path in (archive, binding):
                    self.download.reset_mock()
                    path.write_bytes(b"corrupt")
                    self.assertEqual(cargo_v8_env(target), expected)
                    self.download.assert_called_once()
                    self.assertEqual(path.read_bytes(), self.assets[path.name])

    def test_rejects_bad_downloads_before_caching(self):
        for name in windows_assets(MSVC):
            with self.subTest(name=name), patch.dict(self.assets, {name: b"bad"}):
                with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                    cargo_v8_env(MSVC)
                self.assertFalse((self.cache / name).exists())

    def test_missing_binding_checksum_fails_before_downloading(self):
        self.manifest.write_text(self.manifest.read_text().splitlines()[0])
        with self.assertRaisesRegex(RuntimeError, "Missing SHA-256 for src_binding"):
            cargo_v8_env(MSVC)
        self.download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
