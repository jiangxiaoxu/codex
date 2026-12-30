"""Build and smoke-test the Windows x64 Codex CLI distribution."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
TARGET = "x86_64-pc-windows-msvc"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("The package smoke test requires Windows.")

    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "HEAD"], cwd=ROOT, text=True
    ).strip()
    env = {
        **os.environ,
        "CODEX_REPO_ROOT": str(ROOT),
        "STABLE_GIT_COMMIT": commit,
        "LIBSQLITE3_FLAGS": "SQLITE_DISABLE_INTRINSIC",
    }
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    # Stage beside the destination so a failed build never replaces a usable ZIP.
    with tempfile.TemporaryDirectory(dir=output) as directory:
        stage = Path(directory)
        archive = stage / "package.zip"
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "build_codex_package.py"),
                "--target",
                TARGET,
                "--cargo-profile",
                "release",
                "--package-dir",
                str(stage / "package"),
                "--archive-output",
                str(archive),
            ],
            cwd=ROOT,
            env=env,
            check=True,
        )
        unpacked = stage / "unpacked"
        with zipfile.ZipFile(archive) as package:
            package.extractall(unpacked)
        manifest = json.loads((unpacked / "codex-package.json").read_text("utf-8"))
        version = manifest["version"]
        home = stage / "home"
        home.mkdir()
        smoke_env = {**env, "CODEX_HOME": str(home)}
        for program in ("codex.exe", "codex-exec-server.exe"):
            banner = subprocess.check_output(
                [str(unpacked / "bin" / program), "--version"],
                cwd=unpacked,
                env=smoke_env,
                text=True,
                timeout=45,
            ).strip()
            if not banner.endswith(f" {version}"):
                raise RuntimeError(f"Unexpected version from {program}: {banner!r}")
        for program, flag in (
            ("bin/codex-code-mode-host.exe", "--help"),
            ("codex-path/rg.exe", "--version"),
        ):
            subprocess.run(
                [str(unpacked / program), flag],
                cwd=unpacked,
                env=smoke_env,
                stdout=subprocess.DEVNULL,
                check=True,
                timeout=45,
            )
        destination = output / f"codex-{version}-{TARGET}.zip"
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        archive.replace(destination)
    print(f"codex-cli {version} ({commit})")
    print(f"{digest}  {destination.name}")
    print(f"Verified package at {destination}")


if __name__ == "__main__":
    main()
