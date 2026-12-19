import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import call, patch

import setup


class SetupTests(unittest.TestCase):
    def test_stable_release_only(self):
        releases = [
            {"tag_name": tag, "prerelease": pre, "draft": False}
            for tag, pre in [
                ("data-0.17.1-3", False),
                ("v1.0.0", True),
                ("v0.5.1", False),
            ]
        ]
        with patch.object(setup, "download", return_value=json.dumps(releases)):
            self.assertEqual(setup.release("latest"), "0.5.1")
        for invalid in ("main", "../v1.2.3", "data-0.17.1", "v1.2.3\n"):
            with self.assertRaises(ValueError):
                setup.release(invalid)

    def test_latest_sends_token_on_stdin(self):
        with patch.object(subprocess, "check_output", return_value=b"[]") as curl:
            for server, sent in (
                ("https://github.com", True),
                ("https://ghes.example", False),
            ):
                env = {"GH_TOKEN": "secret", "GITHUB_SERVER_URL": server}
                with patch.dict(os.environ, env), self.assertRaises(ValueError):
                    setup.release("latest")
                args, kwargs = curl.call_args
                self.assertNotIn("secret", " ".join(args[0]))
                self.assertEqual(
                    kwargs["input"], b"Authorization: Bearer secret\n" if sent else None
                )

    def test_hosts(self):
        self.assertEqual(
            setup.asset("Darwin", "arm64"), "cargo-portable-aarch64-apple-darwin.tar.xz"
        )
        self.assertEqual(
            setup.asset("Linux", "x86_64"),
            "cargo-portable-x86_64-unknown-linux-gnu.tar.xz",
        )
        with self.assertRaises(ValueError):
            setup.asset("Linux", "i686")

    def test_verification_precedes_extraction(self):
        name = setup.asset("Windows", "AMD64")
        self.assertEqual(name, "cargo-portable-x86_64-pc-windows-msvc.zip")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("cargo-portable.exe", b"program")
            archive.writestr("other", b"unexpected")
        data = buf.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        checksum = f"{digest} *{name}\n".encode()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(setup, "output") as output,
        ):
            root = Path(tmp)
            for check, payload, pin in [
                (checksum, data + b"x", ""),
                (checksum, data, "0" * 64),
                (checksum + b"other", data, ""),
            ]:
                with (
                    patch.object(setup, "download", side_effect=[check, payload]),
                    self.assertRaises(ValueError),
                ):
                    setup.install("0.5.1", name, pin, root, None)
                output.assert_not_called()
                self.assertEqual(list(root.iterdir()), [])
            output.return_value = "cargo-portable 0.5.1"
            with patch.object(setup, "download", side_effect=[checksum, data]):
                binary, _ = setup.install("0.5.1", name, digest, root, None)
            self.assertEqual(binary.read_bytes(), b"program")
            self.assertFalse((root / "other").exists())
            binary.unlink()
            failure = subprocess.CalledProcessError(1, "gh")
            with (
                patch.object(setup, "download", side_effect=[checksum, data]),
                patch.object(setup, "run", side_effect=failure) as run,
                self.assertRaises(subprocess.CalledProcessError),
            ):
                setup.install("0.7.1", name, "", root, "gh")
            run.assert_called_once_with(
                "gh",
                "attestation",
                "verify",
                root / name,
                "--repo",
                "messense/cargo-portable",
                "--cert-identity",
                "https://github.com/messense/cargo-portable/.github/workflows/release.yml@refs/tags/v0.7.1",
                "--deny-self-hosted-runners",
            )
            self.assertFalse(binary.exists())

    @patch.object(setup, "run")
    @patch.object(
        setup, "output", return_value="cargo portable sysroot --target <target>"
    )
    def test_prepare_by_capability(self, output, run):
        specs = ["aarch64-unknown-linux-gnu.2.17", "x86_64-unknown-freebsd.15"]
        setup.prepare("cp", specs, "true")
        self.assertEqual(
            run.call_args_list,
            [call("cp", "portable", "sysroot", "--target", s) for s in specs],
        )
        for mode in ("headers", "cxx"):
            with self.assertRaises(ValueError):
                setup.prepare("cp", specs, mode)
        output.return_value = "cargo portable prepare --target <spec> [--cxx]"
        setup.prepare("cp", specs, "cxx")
        run.assert_called_with(
            "cp",
            "portable",
            "prepare",
            "--target",
            specs[0],
            "--target",
            specs[1],
            "--cxx",
        )

    @patch.object(setup, "run")
    @patch.object(setup, "output", return_value="rustc 1.99")
    @patch.object(setup, "install", return_value=(Path("bin/cargo-portable"), "digest"))
    def test_runner_files_and_cache_identity(self, install, output, run):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                RUNNER_TEMP=tmp,
                CP_VERSION="v0.5.1",
                CP_PIN="",
                CP_PREPARE="true",
                CP_CACHE="true",
                CP_CLANG="false",
                CP_ATTESTATION="false",
            ),
        ):
            for name in ("PATH", "OUTPUT", "ENV"):
                os.environ["GITHUB_" + name] = str(Path(tmp) / name)

            def key(specs):
                os.environ["CP_TARGETS"] = specs
                setup.main()
                lines = (Path(tmp) / "OUTPUT").read_text().splitlines()
                return dict(line.split("=", 1) for line in lines)["key"]

            first = key(
                "universal2-apple-darwin, aarch64-unknown-linux-gnu.2.17\naarch64-unknown-linux-gnu.2.28"
            )
            run.assert_called_once_with(
                "rustup",
                "target",
                "add",
                "x86_64-apple-darwin",
                "aarch64-apple-darwin",
                "aarch64-unknown-linux-gnu",
            )
            self.assertIn(first, (Path(tmp) / "ENV").read_text())
            specs = "aarch64-unknown-linux-gnu.2.28 universal2-apple-darwin aarch64-unknown-linux-gnu.2.17"
            self.assertEqual(first, key(specs))
            self.assertNotEqual(first, key(specs.replace(".2.17", ".2.18")))
            output.return_value = "rustc 1.100"
            self.assertNotEqual(first, key(specs))
            with self.assertRaises(ValueError):
                key("--help")

    @patch.object(setup, "install")
    @patch("shutil.which", return_value=None)
    def test_attestation_requires_gh(self, which, install):
        env = dict(
            CP_TARGETS="",
            CP_PREPARE="false",
            CP_CACHE="false",
            CP_ATTESTATION="true",
            CP_VERSION="0.7.1",
        )
        with patch.dict(os.environ, env), self.assertRaises(ValueError):
            setup.main()
        which.assert_called_once_with("gh")
        install.assert_not_called()

    @patch.object(setup, "emit")
    @patch.object(setup, "output", return_value="Ubuntu clang version 20.1.0")
    @patch.object(setup, "run")
    @patch("shutil.which", side_effect=[None, "/usr/bin/apt-get", "/usr/bin/clang-20"])
    @patch("os.geteuid", return_value=0, create=True)
    def test_install_clang(self, uid, which, run, output, emit):
        setup.clang("20")
        run.assert_called_with(
            "apt-get", "install", "-y", "--no-install-recommends", "clang-20"
        )
        emit.assert_called_once_with(
            "ENV", "CLANG=" + os.path.abspath("/usr/bin/clang-20")
        )
