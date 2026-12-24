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
      - uses: messense/setup-cargo-portable@v1
        with:
          targets: aarch64-unknown-linux-gnu.2.17
          prepare: 'true'
          cache: 'true'
      - run: cargo portable build --release --target aarch64-unknown-linux-gnu.2.17
```

See the [Linux audit](examples/linux-audit.yml) and [cross-build matrix](examples/matrix.yml) workflows for more examples.

Run after checkout and Rust setup so `rust-toolchain.toml` applies. Hosts: x64 and ARM64 on glibc Linux, macOS or Windows. Requires Bash, curl, Python 3.9+ with lzma (`python` on Windows, `python3` elsewhere), rustup, an active toolchain and, unless `attestation` is `false`, GitHub CLI (preinstalled on GitHub-hosted runners). Configure SDKs and accept licenses separately. Attestation verification uses the job's `github.token`; it needs no extra permissions.

| Input | Default | Behavior |
| --- | --- | --- |
| `version` | `0.11.0` | Exact stable version, optional `v`, or `latest` (asks the GitHub API with the workflow token on github.com, skipping data packs, drafts and prereleases). |
| `sha256` | empty | Additional trusted host archive digest. Always checks the release `.sha256` before extraction and checks the executable version. The sidecar alone trusts the same publisher as the archive. |
| `attestation` | `true` | Verify the host archive's build provenance attestation with `gh attestation verify` before extraction. It must come from the cargo-portable release workflow at the version's tag, so a replaced archive fails even with a matching `.sha256`. Fails if `gh` is missing. Set `false` for releases before v0.7.0, which have no attestations. |
| `targets` | empty | Comma, space or newline separated. Only rustup drops deployment suffixes. Universal2 expands to both macOS architectures. Without targets, skips rustup installation. |
| `clang` | `auto` | Use `CLANG`, then versioned Clang 24 through 16, then `clang`. Set a major such as `20` for `clang-20`, an executable path, or `false` to leave the environment alone. Missing default or numbered packages are installed via apt where available (root or passwordless sudo required). Otherwise preinstall LLVM. |
| `prepare` | `false` | Requires targets when enabled. `true` selects the best available mode. `sysroot` forces sysroots only. `headers` and `cxx` require native preparation and fail if unavailable. |
| `cache` | `false` | Restore before preparation and save after a successful job via actions/cache v5. Only use trusted caches. |

Outputs: `version` (without `v`), `path` (executable), `cache-dir` and `cache-hit` (`true` on exact hit). Subsequent steps inherit `PATH`, `CARGO_PORTABLE_CACHE_DIR` and, when managed, `CLANG`. The isolated cache key includes host OS/architecture, archive digest, version, rustc identity, managed compiler, sorted target specs and preparation mode. It excludes Cargo dependencies, project outputs and rustup. Fetch project dependencies separately. Caches are immutable; change the key prefix in `action.yml` to invalidate them.

## Release compatibility

[v0.11.0](https://github.com/messense/cargo-portable/releases/tag/v0.11.0) supports `cargo portable prepare` and bundles Clang in glibc Linux, macOS, and Windows release archives. Set `clang: 'false'` to let `cargo-portable` use its bundled Clang without setting `CLANG`. Both `prepare: 'true'` and `prepare: headers` warm sysroots and C headers for all requested targets. `prepare: cxx` also builds libc++ and libc++abi with Clang 16+ or Apple Clang 15+. Run `cargo portable cache verify` to check managed cache entries.

Use `cargo portable build --audit` to check build outputs automatically. To [audit transitive ELF dependencies](https://github.com/messense/cargo-portable/pull/31), stage the executable and real runtime libraries under a target root, then run `cargo portable audit --recursive --sysroot ./rootfs --target aarch64-unknown-linux-gnu.2.17 ./rootfs/bin/my-app`. The generated link stubs are not runtime libraries.

If you pin v0.5.1, set `attestation: 'false'`, and `prepare: 'true'` falls back to `sysroot` per target. Explicit `headers` and `cxx` modes require native preparation and fail on that release.

## Development

Run `python3 -m unittest -v` from this directory. The included CI workflow uses `./` to exercise the local Action on three hosts. Run `actionlint .github/workflows/*.yml examples/*.yml` to check the workflows.
