"""Select sandboxed native V8 inputs for a Cargo build."""

import hashlib
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from . import dotslash
from .targets import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / ".github/scripts"))
sys.path.insert(0, str(REPO_ROOT / "codex-rs/scripts"))

import build_cargo_v8


def cargo_v8_env(target: str) -> dict[str, str]:
    if os.environ.get("V8_FROM_SOURCE") in {"true", "1", "yes"}:
        return {}

    archive = os.environ.get("RUSTY_V8_ARCHIVE")
    binding = os.environ.get("RUSTY_V8_SRC_BINDING_PATH")
    if bool(archive) != bool(binding):
        raise RuntimeError(
            "Set RUSTY_V8_ARCHIVE and RUSTY_V8_SRC_BINDING_PATH together."
        )
    if os.environ.get("RUSTY_V8_SKIP_DOWNLOAD") in {"true", "1", "yes"}:
        raise RuntimeError("Unset RUSTY_V8_SKIP_DOWNLOAD to link the selected archive.")
    if archive:
        return {}
    if target in build_cargo_v8.WINDOWS_TARGETS:
        return _windows_v8_env(target)
    return build_cargo_v8.cargo_env(target)


def _windows_v8_env(target: str) -> dict[str, str]:
    # Only this path needs the release helpers and Python 3.11's tomllib.
    import rusty_v8_bazel as v8
    from rusty_v8_module_bazel import parse_checksum_manifest

    version = v8.resolved_v8_crate_version()
    manifest = v8.rusty_v8_checksum_manifest_path(version)
    checksums = parse_checksum_manifest(manifest)
    tag = f"rusty-v8-v{version}"
    cache = dotslash.default_cache_root() / tag
    profile = v8.SANDBOX_ARTIFACT_PROFILE
    archive = cache / v8.staged_archive_name(target, Path("rusty_v8.lib"), profile)
    binding = cache / v8.staged_binding_name(target, profile)
    for path in (archive, binding):
        if path.name not in checksums:
            raise RuntimeError(f"Missing SHA-256 for {path.name} in {manifest}")

    for path in (archive, binding):
        expected = checksums[path.name]
        if path.is_file() and _sha256(path) == expected:
            continue

        # Publish only verified files, even when two package builds share a cache.
        cache.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=cache) as directory:
            download = Path(directory) / path.name
            url = f"https://github.com/openai/codex/releases/download/{tag}/{path.name}"
            dotslash.download_archive(url, download)
            actual = _sha256(download)
            if actual != expected:
                raise RuntimeError(
                    f"{path.name} has SHA-256 {actual}, expected {expected}"
                )
            download.replace(path)

    return {
        "RUSTY_V8_ARCHIVE": str(archive),
        "RUSTY_V8_ARCHIVE_SHA256": checksums[archive.name],
        "RUSTY_V8_SRC_BINDING_PATH": str(binding),
    }


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()
