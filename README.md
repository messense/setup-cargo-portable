# setup-cargo-portable

Install a verified [cargo-portable release](https://github.com/messense/cargo-portable/releases), add targets to the active rustup toolchain and optionally warm and persist its cache.

Save this workflow as `.github/workflows/cross-build.yml` in your Rust project to build for Linux ARM64 with a glibc 2.17 baseline.

```yaml
name: Cross-build Linux ARM64
on: [push, pull_request]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v6
      - uses: dtolnay/rust-toolchain@stable
      - uses: messense/setup-cargo-portable@main
        with:
          targets: aarch64-unknown-linux-gnu.2.17
          prepare: 'true'
          cache: 'true'
      - run: cargo portable build --release --target aarch64-unknown-linux-gnu.2.17
```

See the [Linux audit](examples/linux-audit.yml) and [cross-build matrix](examples/matrix.yml) workflows for more examples.

Run after checkout and Rust setup so `rust-toolchain.toml` applies. Hosts: x64 and ARM64 on glibc Linux, macOS or Windows. Requires Bash, curl, Python 3.9+ with lzma (`python` on Windows, `python3` elsewhere), rustup and an active toolchain. Configure SDKs and accept licenses separately. No GitHub token is required.

| Input | Default | Behavior |
| --- | --- | --- |
| `version` | `0.5.1` | Exact stable version, optional `v`, or `latest` (uses the public GitHub API, skipping data packs, drafts and prereleases). |
| `sha256` | empty | Additional trusted host archive digest. Always checks the release `.sha256` before extraction and checks the executable version. The sidecar alone trusts the same publisher as the archive. |
| `targets` | empty | Comma, space or newline separated. Only rustup drops deployment suffixes. Universal2 expands to both macOS architectures. Without targets, skips rustup installation. |
| `clang` | `auto` | Use `CLANG`, then versioned Clang 24 through 16, then `clang`. Set a major such as `20` for `clang-20`, an executable path, or `false` to leave the environment alone. Missing default or numbered packages are installed via apt where available (root or passwordless sudo required). Otherwise preinstall LLVM. |
| `prepare` | `false` | Requires targets when enabled. `true` selects the best available mode. `sysroot` forces sysroots only. `headers` and `cxx` require native preparation and fail if unavailable. |
| `cache` | `false` | Restore before preparation and save after a successful job via actions/cache v5. Only use trusted caches. |

Outputs: `version` (without `v`), `path` (executable), `cache-dir` and `cache-hit` (`true` on exact hit). Subsequent steps inherit `PATH`, `CARGO_PORTABLE_CACHE_DIR` and, when managed, `CLANG`. The isolated cache key includes host OS/architecture, archive digest, version, rustc identity, managed compiler, sorted target specs and preparation mode. It excludes Cargo dependencies, project outputs and rustup. Fetch project dependencies separately. Caches are immutable; change the key prefix in `action.yml` to invalidate them.

## Release compatibility

[v0.5.1](https://github.com/messense/cargo-portable/releases/tag/v0.5.1) supports `sysroot` and direct ELF `audit`. `prepare: 'true'` runs `sysroot` per spec on this release. Builds can still download headers or libraries. For C++ use Clang 20+ or Apple Clang 17+ on this release.

[Upstream main at 808a96a](https://github.com/messense/cargo-portable/commit/808a96a) also reports 0.5.1, so the Action checks CLI help rather than comparing version numbers. When available, `true` and `headers` use `prepare` with repeated `--target` flags; `cxx` adds `--cxx`. Main also adds `cache`, `doctor`, `targets` and [recursive ELF auditing](https://github.com/messense/cargo-portable/pull/31). These commands and flags are **not in v0.5.1**. The Action installs releases only.

For a CLI with #31, stage the executable and real runtime libraries under a target root, then run `cargo portable audit --recursive --sysroot ./rootfs --target aarch64-unknown-linux-gnu.2.17 ./rootfs/bin/my-app`. The generated link stubs are not runtime libraries.

## Development

Run `python3 -m unittest -v` from this directory. The included CI workflow uses `./` to exercise the local Action on three hosts. Run `actionlint .github/workflows/*.yml examples/*.yml` to check the workflows.
