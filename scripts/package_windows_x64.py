"""Build a portable Windows x64 ZIP and a self-contained npm package."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from package_windows_npm import TARGET
from package_windows_npm import build_npm_package


ROOT = Path(__file__).resolve().parents[1]


def publish_archives(archive: Path, tarball: Path, output: Path) -> None:
    zip_path = output / tarball.with_suffix(".zip").name
    npm_path = output / tarball.name
    digests = {}
    for source, destination in ((archive, zip_path), (tarball, npm_path)):
        with source.open("rb") as stream:
            digests[destination.name] = hashlib.file_digest(stream, "sha256").hexdigest()

    # Windows can refuse to replace an open file. Restore the previous pair
    # if the second rename fails during a rebuild of the same version.
    previous = archive.parent / "previous.zip"
    if zip_path.is_file():
        zip_path.replace(previous)
    try:
        archive.replace(zip_path)
        tarball.replace(npm_path)
    except OSError:
        if previous.exists():
            previous.replace(zip_path)
        elif not archive.exists():
            zip_path.replace(archive)
        raise
    for name, digest in digests.items():
        print(f"{digest}  {name}")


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
    # Build and verify both formats before replacing either previous artifact.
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
        tarball = build_npm_package(unpacked, stage, version)
        with zipfile.ZipFile(archive, "a") as package:
            for name in ("LICENSE", "NOTICE"):
                package.write(ROOT / name, name)
        print(f"codex-cli {version} ({commit})")
        publish_archives(archive, tarball, output)
    print(f"Packages written to {output}")


if __name__ == "__main__":
    main()
