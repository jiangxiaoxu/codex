# Codex package builder

This package contains the implementation behind `scripts/build_codex_package.py`.
The top-level script is the stable executable entry point; these modules keep the
package-building logic split by responsibility.

## Windows x64 distribution

On Windows, install Git, Python 3.11 or later, Rust via rustup, and Visual
Studio Build Tools with the Desktop development with C++ workload and a
Windows SDK. From the repository root, run the following command.

```powershell
python scripts/package_windows_x64.py
```

The script builds the CLI and its helpers using the release profile and the
committed Cargo lockfile. It unpacks the ZIP, checks the CLI and executor
versions against the manifest, and starts the Code Mode host and ripgrep.
It uses the same verified files for the npm package. Both artifacts and their
SHA-256 digests are reported at the end. Use `--output-dir` to override `dist`.

- Extract all of `codex-<version>-x86_64-pc-windows-msvc.zip` for portable
  use. Run `bin\codex.exe` with the resource directories beside `bin`.
- Install `codex-<version>-x86_64-pc-windows-msvc.tgz` with npm to use the
  fork through the global `codex` command. The archive includes the Windows
  x64 dependency and works offline.

In the fork, open **Actions → Package Codex for Windows x64 → Run workflow**,
select `release`, and download either file from **Artifacts** on the completed
run. The manual workflow checks both launch paths in an isolated npm prefix
on a GitHub-hosted Windows runner. It limits parallel jobs, disables LTO and
debug symbols, and keeps release optimizations. Both builds produce unsigned
CLI packages without the separate native voice runtime. Neither publishes
to npm or creates a GitHub Release.

### Install or replace a fork build

The fork uses the Cargo workspace version for the binaries, package metadata
and filenames. For example, the first build based on upstream
`rust-v0.180.0` has version `0.180.0-jiangxiaoxu-fork.1` and Git tag
`v0.180.0-jiangxiaoxu-fork.1`. SemVer orders this prerelease before
`0.180.0`. Use a new suffix for each new build on the same upstream release.

The private tarball keeps the package name `@openai/codex` so installing it
replaces the global npm CLI for this prefix. Finish active work and close
clients that use the binaries before switching. With Windows x64 Node.js
and npm installed, run these commands in a regular PowerShell window from
the repository root, adjusting the path if you downloaded the tarball.

```powershell
npm i -g --offline .\dist\codex-0.180.0-jiangxiaoxu-fork.1-x86_64-pc-windows-msvc.tgz
codex --version
```

The banner should be `codex-cli 0.180.0-jiangxiaoxu-fork.1`. A client that uses
the managed Windows app-server daemon can keep running a different build.
To switch that daemon too, use the same Windows user and `CODEX_HOME` as
the client. Run these commands without elevation and confirm the package
path and version when prompted. Replacing a running daemon restarts it and
can interrupt active or queued work.

```powershell
codex app-server daemon update --from-cli
codex app-server daemon start
codex app-server daemon version
```

Check `appServerVersion` before reopening the client. The daemon stays pinned
until you explicitly change it. Repeat the install and pin steps for a new
fork tarball. The standard `codex update` command can replace the npm CLI with
an upstream build while leaving a pinned daemon unchanged.

To restore the latest public versions, close clients again and run the
following commands online. The daemon update without `--from-cli` restores
the production update channel. Skip the daemon commands if you only installed
the CLI and never selected the fork as your daemon.

```powershell
npm i -g @openai/codex@latest
codex --version
codex app-server daemon update
codex app-server daemon start
codex app-server daemon version
```

## General package builder

Run the builder through `just`:

```bash
just assemble-codex-package --help
just assemble-codex-package --variant codex-app-server
just assemble-codex-package --target x86_64-unknown-linux-gnu
```

The builder creates a canonical Codex package directory:

```text
.
├── codex-package.json
├── bin
│   ├── <entrypoint>[.exe]
│   ├── codex-code-mode-host[.exe]
│   └── codex-exec-server[.exe]
├── codex-resources
│   ├── bwrap                             # Linux only
│   ├── codex-command-runner.exe          # Windows only
│   └── codex-windows-sandbox-setup.exe   # Windows only
└── codex-path
    └── rg[.exe]
```

The package directory is the primary artifact. Archive formats such as
`.tar.gz`, `.tar.zst`, and `.zip` are serializations of that directory.
The `execServer` field in `codex-package.json` advertises the packaged executor.
Installers use its presence to repair a missing executor while accepting older
packages that predate the standalone binary.

If `--target` is omitted, the builder uses the release target for the current
host platform. On Linux, that default is a musl target to match Codex release
artifacts; pass a GNU Linux target explicitly for native glibc local builds. If
`--package-dir` is omitted, the builder creates a new temporary directory and
prints its path after the package is built.

The `--variant` flag selects the package entrypoint. Supported variants are
`codex` and `codex-app-server`. The `--package-version` flag sets the version in
`codex-package.json`; it defaults to `[workspace.package].version` in
`codex-rs/Cargo.toml`.

## Source-built artifacts

Artifacts built from this repository are built by the package builder in one
grouped `cargo build` command per package when they are needed and no prebuilt
override was provided:

- all targets: the selected entrypoint, unless `--entrypoint-bin` is provided
- all targets: `codex-code-mode-host`, unless `--code-mode-host-bin` is provided
- all targets: `codex-exec-server`, unless `--exec-server-bin` is provided
- Linux targets: `bwrap`, unless `--bwrap-bin` is provided
- Windows targets: `codex-command-runner` and `codex-windows-sandbox-setup`,
  unless the corresponding prebuilt helper flags are provided

The default cargo profile is `dev-small` because local iteration should favor
fast, small builds. Release jobs should pass `--cargo-profile release` and an
explicit target. Release jobs that already built and signed/notarized the
entrypoint should pass `--entrypoint-bin` so the package contains that exact
binary instead of rebuilding it.

Release jobs should likewise pass `--code-mode-host-bin` and `--exec-server-bin`
so the package preserves the signed host and executor beside the entrypoint.

On Linux and macOS, the builder strips symbols from the **package copies** of
source-built release-profile entrypoint, code-mode host, and executor binaries. Cargo outputs
retain their symbols for debugging. The default `--strip auto` also preserves
development/profiling builds and prebuilt inputs
byte-for-byte, including signatures. Use `--strip all` to also strip prebuilt
first-party executable copies, or `--strip none` to keep symbols in every package copy.
Strip before production signing; `--strip all` is not appropriate for inputs
whose release signatures must be preserved. Windows MSVC symbols are separate
PDB files and are not included in the package.

macOS uses `xcrun strip -S -x`, matching the release pipeline and preserving
executable ad-hoc signatures. Linux uses `llvm-strip`, a target-prefixed GNU
strip, or native GNU strip when the host architecture matches. For cross builds,
install `llvm-strip` or pass `--strip-tool /path/to/target-strip`. Missing tools
or strip failures fail the build; use `--strip none` to deliberately opt out.
Third-party resources are copied unchanged. In particular, never strip `bwrap`
after its integrity digest has been embedded in Codex.

Release jobs that already built package resource binaries should also pass the
corresponding resource flags: `--bwrap-bin` for Linux packages, and
`--codex-command-runner-bin` plus `--codex-windows-sandbox-setup-bin` for
Windows packages. This keeps package archive creation as a pure staging step
after signing instead of rebuilding resources.

When compiling `codex-code-mode-host` for Windows MSVC, the builder downloads
the matching sandboxed V8 archive and Rust bindings from the Codex release
specified by the locked V8 version. It verifies both files against the
repository's SHA-256 manifest under `third_party/v8` before using them.
Other targets use Bazel by default. Set `V8_FROM_SOURCE=1` to build V8 from
source, or supply both `RUSTY_V8_ARCHIVE` and `RUSTY_V8_SRC_BINDING_PATH`.
Supplying `--code-mode-host-bin` skips V8 setup entirely.

`rg` is not built from this repository, so the builder fetches it from the
DotSlash manifest at `scripts/codex_package/rg`. Downloaded archives are cached
under `$TMPDIR/codex-package/<target>-rg` and are reused only after the recorded
size and SHA-256 digest have been verified. Pass `--rg-bin` to use a local
ripgrep executable instead.
