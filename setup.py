import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

REPO = "messense/cargo-portable"


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def run(*args):
    subprocess.run(args, check=True)


def download(url, token=""):
    # curl reads the header from stdin, so the token stays out of its arguments.
    header = ["-H", "@-"] if token else []
    return subprocess.check_output(
        [
            "curl",
            "-q",
            "-fsSL",
            "--proto",
            "=https",
            "--retry",
            "3",
            "--max-time",
            "180",
            *header,
            url,
        ],
        input=f"Authorization: Bearer {token}\n".encode() if token else None,
    )


def release(value):
    if value == "latest":
        # Without a token the API allows 60 requests an hour per IP address,
        # which runners share. The workflow token is valid only on github.com.
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        token = os.environ.get("GH_TOKEN", "") if server == "https://github.com" else ""
        releases = json.loads(
            download(
                f"https://api.github.com/repos/{REPO}/releases?per_page=100", token
            )
        )
        value = next(
            (
                r["tag_name"]
                for r in releases
                if not r["prerelease"]
                and not r["draft"]
                and re.fullmatch(r"v\d+\.\d+\.\d+", r["tag_name"])
            ),
            "",
        )
    if not re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", value):
        raise ValueError("Expected a stable cargo-portable version like 0.10.0 or latest")
    return value.lstrip("v")


def asset(system, machine):
    arch = {
        "x86_64": "x86_64",
        "amd64": "x86_64",
        "arm64": "aarch64",
        "aarch64": "aarch64",
    }.get(machine.lower())
    host = {
        "Linux": "unknown-linux-gnu.tar.xz",
        "Darwin": "apple-darwin.tar.xz",
        "Windows": "pc-windows-msvc.zip",
    }.get(system)
    if not arch or not host:
        raise ValueError(f"Unsupported host: {system} {machine}")
    return f"cargo-portable-{arch}-{host}"


def install(version, name, pin, directory, gh):
    url = f"https://github.com/{REPO}/releases/download/v{version}/{name}"
    checksum = download(url + ".sha256").decode().strip()
    match = re.fullmatch(
        r"([a-fA-F0-9]{64})(?:\s+\*?" + re.escape(name) + ")?", checksum
    )
    if not match:
        raise ValueError(f"Invalid checksum file for {name}")
    archive = directory / name
    data = download(url)
    digest = hashlib.sha256(data).hexdigest()
    if digest != match[1].lower() or (pin and digest != pin.lower()):
        raise ValueError(f"SHA-256 mismatch for {name}")
    archive.write_bytes(data)
    if gh:
        workflow = f"https://github.com/{REPO}/.github/workflows/release.yml"
        run(
            gh,
            "attestation",
            "verify",
            archive,
            "--repo",
            REPO,
            "--cert-identity",
            f"{workflow}@refs/tags/v{version}",
            "--deny-self-hosted-runners",
        )
    # Read only the expected member, never unpack arbitrary archive paths.
    if name.endswith(".zip"):
        binary = directory / "cargo-portable.exe"
        with zipfile.ZipFile(archive) as z:
            binary.write_bytes(z.read(binary.name))
    else:
        binary = directory / "cargo-portable"
        with tarfile.open(archive) as tar:
            member = tar.getmember(name[:-7] + "/cargo-portable")
            if not member.isfile():
                raise ValueError("Expected a regular cargo-portable executable")
            binary.write_bytes(tar.extractfile(member).read())
    archive.unlink()
    binary.chmod(0o755)
    if output(binary, "--version") != f"cargo-portable {version}":
        raise ValueError("Unexpected cargo-portable version")
    return binary, digest


def targets(value):
    specs = []
    for spec in re.findall(r"[^,\s]+", value):
        if not re.fullmatch(r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)+(?:\.[0-9]+)*", spec):
            raise ValueError(f"Invalid target: {spec!r}")
        if spec.split(".")[0] == "universal2-apple-darwin":
            specs.extend(
                spec.replace("universal2", arch) for arch in ("x86_64", "aarch64")
            )
        else:
            specs.append(spec)
    return list(dict.fromkeys(specs))


def prepare(binary, specs, mode):
    if mode == "false":
        return
    help_text = output(binary, "--help")
    native = "cargo portable prepare " in help_text
    if mode == "sysroot" or (mode == "true" and not native):
        if "cargo portable sysroot " not in help_text:
            raise ValueError("This release lacks sysroot preparation")
        print("Preparing sysroots only (no header or libc++ prefetch)", flush=True)
        for spec in specs:
            run(binary, "portable", "sysroot", "--target", spec)
        return
    if not native or (mode == "cxx" and "--cxx" not in help_text):
        raise ValueError(
            f"prepare={mode} requires a release with cargo portable prepare"
        )
    args = [arg for spec in specs for arg in ("--target", spec)]
    if mode == "cxx":
        args.append("--cxx")
    run(binary, "portable", "prepare", *args)


def emit(file, line):
    if "\n" in line or "\r" in line:
        raise ValueError("Unexpected newline in runner file value")
    with open(os.environ["GITHUB_" + file], "a", encoding="utf-8") as f:
        print(line, file=f)


def clang(value):
    if value == "false":
        return "unmanaged"
    major = re.fullmatch("[0-9]+", value)
    name = "clang-" + value if major else value
    if value == "auto":
        name = os.environ.get("CLANG") or next(
            (f"clang-{n}" for n in range(24, 15, -1) if shutil.which(f"clang-{n}")),
            "clang",
        )
    path = shutil.which(name)
    if not path and (major or name == "clang") and shutil.which("apt-get"):
        sudo = [] if os.geteuid() == 0 else ["sudo", "-n"]
        run(*sudo, "apt-get", "update")
        run(*sudo, "apt-get", "install", "-y", "--no-install-recommends", name)
        path = shutil.which(name)
    if not path:
        raise ValueError(
            f"Cannot find {name}; install LLVM or set clang: false for pure Rust"
        )
    path = os.path.abspath(path)
    info = output(path, "--version")
    if major and not re.search(rf"clang version {value}\.", info):
        raise ValueError(f"{path} does not report Clang {value}")
    print(info)
    emit("ENV", "CLANG=" + path)
    return path + "\n" + info


def main():
    env = os.environ
    specs = targets(env["CP_TARGETS"])
    mode = env["CP_PREPARE"]
    if mode not in ("false", "true", "sysroot", "headers", "cxx"):
        raise ValueError("Invalid prepare mode")
    if mode != "false" and not specs:
        raise ValueError("Preparation requires targets")
    if sys.argv[1:] == ["prepare"]:
        return prepare(env["CP_BINARY"], specs, mode)
    if env["CP_CACHE"] not in ("true", "false"):
        raise ValueError("cache must be true or false")
    if env["CP_ATTESTATION"] not in ("true", "false"):
        raise ValueError("attestation must be true or false")
    gh = None
    if env["CP_ATTESTATION"] == "true":
        gh = shutil.which("gh")
        if not gh:
            raise ValueError(
                "Attestation verification needs gh; install GitHub CLI or set attestation: false"
            )
    version = release(env["CP_VERSION"])
    name = asset(platform.system(), platform.machine())
    temp = Path(env["RUNNER_TEMP"])
    directory = Path(tempfile.mkdtemp(prefix="cargo-portable-", dir=temp))
    binary, digest = install(version, name, env["CP_PIN"], directory, gh)
    print(f"Verified {name} v{version}: {digest}", flush=True)
    if specs:
        run("rustup", "target", "add", *dict.fromkeys(s.split(".")[0] for s in specs))
    compiler = clang(env["CP_CLANG"])
    identity = [version, digest, sorted(specs), mode, output("rustc", "-vV"), compiler]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    cache = temp / "cargo-portable-cache" / key
    cache.mkdir(parents=True, exist_ok=True)
    emit("PATH", str(directory))
    emit("ENV", f"CARGO_PORTABLE_CACHE_DIR={cache}")
    emit("OUTPUT", f"cache-dir={cache}")
    emit("OUTPUT", f"key={key}")
    emit("OUTPUT", f"path={binary}")
    emit("OUTPUT", f"version={version}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"setup-cargo-portable: {error}")
