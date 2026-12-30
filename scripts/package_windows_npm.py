"""Bundle the verified Windows x64 distribution and npm launcher for offline use."""

import gzip
import io
import json
from pathlib import Path
import tarfile


ROOT = Path(__file__).resolve().parents[1]
TARGET = "x86_64-pc-windows-msvc"
PLATFORM_PACKAGE = "@openai/codex-win32-x64"


def _add_file(archive: tarfile.TarFile, name: str, source: Path | bytes) -> None:
    # Use stable archive metadata and stream the large native binaries directly.
    member = tarfile.TarInfo(f"package/{name}")
    member.mode = 0o755 if name.endswith(".exe") or name == "bin/codex.js" else 0o644
    if isinstance(source, bytes):
        member.size = len(source)
        archive.addfile(member, io.BytesIO(source))
    else:
        member.size = source.stat().st_size
        with source.open("rb") as stream:
            archive.addfile(member, stream)


def build_npm_package(unpacked: Path, output_dir: Path, version: str) -> Path:
    """Wrap the unpacked release ZIP without changing its native package layout."""
    if output_dir.resolve().is_relative_to(unpacked.resolve()):
        raise ValueError("The npm archive must be outside the unpacked directory")
    native = json.loads((unpacked / "codex-package.json").read_text("utf-8"))
    if (
        native["target"] != TARGET
        or native["version"] != version
        or native["entrypoint"] != "bin/codex.exe"
        or not (unpacked / "bin/codex.exe").is_file()
    ):
        raise ValueError(f"Expected a Windows x64 Codex package for version {version}")

    cli = ROOT / "codex-cli"
    launcher = json.loads((cli / "package.json").read_text("utf-8"))
    common = {
        "version": version,
        "private": True,
        "description": "Unofficial Windows x64 build of the jiangxiaoxu/codex fork.",
        "repository": {
            "type": "git",
            "url": "git+https://github.com/jiangxiaoxu/codex.git",
        },
        "license": launcher["license"],
        "os": ["win32"],
        "cpu": ["x64"],
    }
    # Keep the package names resolved by the stock launcher and desktop integration.
    # Bundling the dependency avoids any registry lookup during installation.
    package = {
        **common,
        "name": launcher["name"],
        "bin": launcher["bin"],
        "type": launcher["type"],
        "engines": launcher["engines"],
        "dependencies": {PLATFORM_PACKAGE: version},
        "bundleDependencies": [PLATFORM_PACKAGE],
    }
    platform = {**common, "name": PLATFORM_PACKAGE}
    platform_dir = f"node_modules/{PLATFORM_PACKAGE}/"

    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"codex-{version}-{TARGET}.tgz"
    with (
        gzip.GzipFile(destination, "wb", compresslevel=6, mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as archive,
    ):
        for prefix, manifest in (("", package), (platform_dir, platform)):
            data = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
            _add_file(archive, f"{prefix}package.json", data)
            for name in ("LICENSE", "NOTICE"):
                _add_file(archive, prefix + name, ROOT / name)
        _add_file(archive, "bin/codex.js", cli / "bin/codex.js")
        for path in sorted(unpacked.rglob("*")):
            if path.is_file():
                relative = path.relative_to(unpacked).as_posix()
                _add_file(archive, f"{platform_dir}vendor/{TARGET}/{relative}", path)
    return destination
