"""Hermetic contract tests for the Dev Container files: no Docker, apt or network."""

import base64
import contextlib
import copy
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "devcontainer" / "base"
INSTALLER = BASE / "install_toolchain.py"
WORKFLOW = ROOT / ".github" / "workflows" / "devcontainer.yml"
POST_CREATE = ROOT / "scripts" / "dev" / "post-create"
# Composed, so that this file does not itself name the container user's home.
CONTAINER_HOME = "/".join(["", "home", "vscode"])


def load_installer():
    spec = importlib.util.spec_from_file_location("install_toolchain", INSTALLER)
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # Keep __pycache__ out of the Docker build context.
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


toolchain = load_installer()
INPUTS_BYTES = (BASE / "toolchain.inputs.json").read_bytes()
INPUTS = json.loads(INPUTS_BYTES)
LOCK = BASE / "toolchain.lock.json"


def ci_versions() -> dict[str, str]:
    text = (ROOT / ".github" / "workflows" / "verify.yml").read_text(encoding="utf-8")
    return {
        tool: re.search(rf'^\s*{tool}-version:\s*"([^"]+)"\s*$', text, re.M).group(1)
        for tool in ("bun", "node")
    }


def synthetic_entry(platform: str) -> dict:
    return {
        "apt": {name: f"1.0-{index}" for index, name in enumerate(INPUTS["apt"], 1)},
        "artifacts": {
            tool: {
                "version": source["version"],
                "url": source["url"][platform],
                "sha256": hashlib.sha256(f"{tool} {platform}".encode()).hexdigest(),
            }
            for tool, source in INPUTS["artifacts"].items()
        },
    }


def shared_pins() -> dict:
    return {
        "inputsSha256": hashlib.sha256(INPUTS_BYTES).hexdigest(),
        "base": INPUTS["base"],
        "debianSnapshot": INPUTS["debianSnapshot"],
    }


def synthetic_lock() -> dict:
    return {
        "format": 1,
        **shared_pins(),
        "platforms": {platform: synthetic_entry(platform) for platform in toolchain.PLATFORMS},
    }


def synthetic_report(platform: str) -> dict:
    return {"format": 1, "platform": platform, **shared_pins(), **synthetic_entry(platform)}


def block(report: dict, platform: str | None = None) -> str:
    line = json.dumps(report, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(line.encode("utf-8")).hexdigest()
    platform = platform or report["platform"]
    return f"workflow-toolchain-resolution v1 {platform} sha256={digest}\n{line}\n"


class TemporaryCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="devcontainer-")
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)

    def file(self, name: str, content: str | bytes | dict) -> str:
        path = self.tmp / name
        if isinstance(content, dict):
            content = json.dumps(content)
        path.write_bytes(content.encode() if isinstance(content, str) else content)
        return str(path)

    def call(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = toolchain.main(list(argv))
        return code, out.getvalue(), err.getvalue()


class InputsAndLockTest(unittest.TestCase):
    def test_real_inputs_are_valid_and_match_ci(self) -> None:
        inputs = toolchain.validate_inputs(copy.deepcopy(INPUTS))
        toolchain.check_ci_versions(inputs, ci_versions())

    def test_dockerfile_repeats_the_inputs(self) -> None:
        text = (BASE / "Dockerfile").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^FROM\s+(\S+)", text, re.M), [INPUTS["base"]])
        self.assertEqual(
            re.findall(r"^ARG DEBIAN_SNAPSHOT=(\S+)", text, re.M), [INPUTS["debianSnapshot"]]
        )
        self.assertIn("ARG TOOLCHAIN_MODE=locked\n", text)
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
        self.assertEqual(
            (lock["base"], lock["debianSnapshot"]), (INPUTS["base"], INPUTS["debianSnapshot"])
        )

    def test_real_lock_is_valid_and_matches_inputs_and_ci(self) -> None:
        lock = toolchain.validate_lock(json.loads(LOCK.read_text(encoding="utf-8")), INPUTS_BYTES)
        for entry in lock["platforms"].values():
            toolchain.check_ci_versions(entry, ci_versions())

    def test_real_lock_is_refused_with_altered_inputs(self) -> None:
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(toolchain.ToolchainError, "inputsSha256"):
            toolchain.validate_lock(lock, INPUTS_BYTES + b"\n")

    def test_build_context_admits_only_the_toolchain_files(self) -> None:
        lines = (BASE / ".dockerignore").read_text(encoding="utf-8").split()
        self.assertEqual(lines[0], "*")
        self.assertEqual(
            set(lines[1:]),
            {
                "!Dockerfile",
                "!.dockerignore",
                "!toolchain.inputs.json",
                "!toolchain.lock.json",
                "!install-toolchain.sh",
                "!install_toolchain.py",
            },
        )

    def test_synthetic_lock_is_valid(self) -> None:
        toolchain.validate_lock(synthetic_lock(), INPUTS_BYTES)

    def test_negative_locks_are_refused(self) -> None:
        def missing(lock):
            del lock["platforms"]["linux/arm64"]

        def extra(lock):
            lock["platforms"]["linux/arm/v7"] = lock["platforms"]["linux/arm64"]

        def pin(lock):
            return lock["platforms"]["linux/amd64"]["artifacts"]["bun"]

        cases = {
            "missing platform": missing,
            "extra platform": extra,
            "non-HTTPS URL": lambda lock: pin(lock).update(url="http://example.test/bun.zip"),
            "uppercase checksum": lambda lock: pin(lock).update(sha256="A" * 64),
            "short checksum": lambda lock: pin(lock).update(sha256="a" * 63),
        }
        for label, mutate in cases.items():
            with self.subTest(label):
                lock = synthetic_lock()
                mutate(lock)
                with self.assertRaises(toolchain.ToolchainError):
                    toolchain.validate_lock(lock, INPUTS_BYTES)

    def test_version_differing_from_ci_is_refused(self) -> None:
        for tool in ("bun", "node"):
            with self.subTest(tool):
                inputs = copy.deepcopy(INPUTS)
                inputs["artifacts"][tool]["version"] = "0.0.1"
                with self.assertRaisesRegex(toolchain.ToolchainError, "differs from CI"):
                    toolchain.check_ci_versions(inputs, ci_versions())

    def test_bootstrap_refuses_an_unknown_mode_before_any_step(self) -> None:
        result = subprocess.run(
            ["bash", str(BASE / "install-toolchain.sh"), "update", "linux/amd64"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown TOOLCHAIN_MODE: update", result.stderr)

    def test_bootstrap_names_buildkit_when_the_platform_is_empty(self) -> None:
        # The legacy Docker builder leaves TARGETPLATFORM empty.
        result = subprocess.run(
            ["bash", str(BASE / "install-toolchain.sh"), "locked", ""],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("TARGETPLATFORM is empty; build with BuildKit", result.stderr)


class CommandLineTest(TemporaryCase):
    def run_script(self, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", str(INSTALLER), *argv],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_exit_codes(self) -> None:
        lock = self.file("lock.json", synthetic_lock())
        missing_pin = synthetic_lock()
        del missing_pin["platforms"]["linux/amd64"]["artifacts"]["ruff"]["sha256"]
        missing_pin = self.file("missing-pin.json", missing_pin)
        check = ("--check", "--lock")
        cases = (
            (0, ("--help",)),
            (0, (*check, lock, "--platform", "linux/amd64")),
            (2, (*check, lock, "--platform", "linux/amd64", "--unknown")),
            (2, ("--lock", lock)),
            (2, ("--check", "--compare", "--lock", lock)),
            (2, (*check, lock)),
            (1, (*check, lock, "--platform", "linux/riscv64")),
            (1, (*check, str(self.tmp / "absent.json"), "--platform", "linux/amd64")),
            (1, (*check, missing_pin, "--platform", "linux/amd64")),
        )
        for code, argv in cases:
            with self.subTest(argv=argv):
                result = self.run_script(*argv)
                self.assertEqual(result.returncode, code, result.stderr)
                if code:
                    self.assertTrue(result.stderr)

    def test_check_accepts_the_real_lock(self) -> None:
        for platform in toolchain.PLATFORMS:
            with self.subTest(platform):
                result = self.run_script("--check", "--lock", str(LOCK), "--platform", platform)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_import_performs_no_io(self) -> None:
        probe = """
import sys, __future__, argparse, hashlib, http.client, json, os, re, subprocess, tarfile, tempfile
import time, urllib.parse, urllib.request, zipfile, pathlib
code = compile(open(sys.argv[1], encoding="utf-8").read(), sys.argv[1], "exec")
events = []
watched = ("open", "os.", "subprocess.", "socket.", "urllib.", "shutil.", "tempfile.")
sys.addaudithook(lambda name, args: events.append(name) if name.startswith(watched) else None)
exec(code, {"__name__": "install_toolchain", "__doc__": None})
seen = list(events)
print(seen)
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", probe, str(INSTALLER)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "[]"), result.stderr)


class InstallTest(TemporaryCase):
    """The locked and resolve steps with apt, dpkg, download and install replaced."""

    def setUp(self) -> None:
        super().setUp()
        self.downloads = self.tmp / "downloads"
        self.downloads.mkdir()
        self.inputs = self.file("inputs.json", INPUTS_BYTES)
        self.baseline = self.file("base.tsv", "installed\tbash\t1.0-1\ninstalled\tdash\t1\n")
        self.report = self.tmp / "out" / "report.json"
        entry = synthetic_entry("linux/amd64")
        self.installed = {**entry["apt"], "dash": "1", "libadded": "2.0"}
        self.apt = self.replace("apt_install")
        self.replace("installed_packages", return_value=self.installed)
        self.download = self.replace("download", side_effect=self.fake_download)
        self.install_artifact = self.replace("install_artifact")
        patcher = mock.patch.object(tempfile, "tempdir", str(self.downloads))
        patcher.start()
        self.addCleanup(patcher.stop)

    def replace(self, name: str, **options) -> mock.Mock:
        patcher = mock.patch.object(toolchain, name, **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    @staticmethod
    def fake_download(url: str, destination: Path) -> None:
        for tool, source in INPUTS["artifacts"].items():
            for platform, candidate in source["url"].items():
                if candidate == url:
                    destination.write_bytes(f"{tool} {platform}".encode())

    def install(self, mode: str, lock: dict | None = None, inputs: str | None = None):
        argv = [f"--{mode}", "--inputs", inputs or self.inputs, "--platform", "linux/amd64"]
        argv += ["--report", str(self.report), "--baseline", self.baseline]
        if lock is not None:
            argv += ["--lock", self.file("lock.json", lock)]
        elif mode == "locked":
            argv += ["--lock", str(self.tmp / "absent.json")]
        return self.call(*argv)

    def assert_nothing_installed(self) -> None:
        self.install_artifact.assert_not_called()
        self.assertEqual(list(self.downloads.iterdir()), [])
        self.assertFalse(self.report.exists())

    def test_locked_installs_the_pins_and_reports_the_added_set(self) -> None:
        lock = synthetic_lock()
        code, _, err = self.install("locked", lock)
        self.assertEqual(code, 0, err)
        pins = lock["platforms"]["linux/amd64"]["apt"]
        self.apt.assert_called_once_with([f"{n}={v}" for n, v in sorted(pins.items())])
        self.assertEqual(self.install_artifact.call_count, len(toolchain.TOOLS))
        report = toolchain.validate_report(json.loads(self.report.read_text()))
        self.assertEqual(report["apt"], {**pins, "libadded": "2.0"})
        self.assertEqual(list(self.downloads.iterdir()), [])

    def test_resolve_reports_computed_checksums(self) -> None:
        code, _, err = self.install("resolve")
        self.assertEqual(code, 0, err)
        self.apt.assert_called_once_with(INPUTS["apt"])
        report = json.loads(self.report.read_text())
        self.assertEqual(report["artifacts"], synthetic_entry("linux/amd64")["artifacts"])
        self.assertEqual(report["inputsSha256"], shared_pins()["inputsSha256"])

    def test_checksum_mismatch_installs_nothing(self) -> None:
        lock = synthetic_lock()
        lock["platforms"]["linux/amd64"]["artifacts"]["ruff"]["sha256"] = "0" * 64
        code, _, err = self.install("locked", lock)
        self.assertEqual(code, 1)
        self.assertIn("checksum mismatch for ruff", err)
        self.assert_nothing_installed()

    def test_failed_download_installs_nothing(self) -> None:
        self.download.side_effect = OSError("unreachable")
        code, _, err = self.install("resolve")
        self.assertEqual(code, 1)
        self.assertIn("download failed for bun", err)
        self.assert_nothing_installed()

    def test_locked_without_a_lock_fails(self) -> None:
        code, _, err = self.install("locked")
        self.assertEqual(code, 1)
        self.assertIn("lock missing", err)
        self.apt.assert_not_called()

    def test_bootstrap_python_differing_from_the_pin_fails(self) -> None:
        self.installed["python3"] = "9.9"
        code, _, err = self.install("locked", synthetic_lock())
        self.assertEqual(code, 1)
        self.assertIn("python3", err)
        self.apt.assert_not_called()
        self.assert_nothing_installed()

    def test_resolve_refuses_a_non_https_url(self) -> None:
        inputs = copy.deepcopy(INPUTS)
        inputs["artifacts"]["bun"]["url"]["linux/amd64"] = "http://example.test/bun.zip"
        code, _, err = self.install("resolve", inputs=self.file("http.json", inputs))
        self.assertEqual(code, 1)
        self.assertIn("not HTTPS", err)
        self.download.assert_not_called()
        self.assert_nothing_installed()


class ArtifactExtractionTest(TemporaryCase):
    def test_zip_tar_and_node_layouts(self) -> None:
        prefix = self.tmp / "prefix"
        with zipfile.ZipFile(self.tmp / "bun", "w") as bundle:
            bundle.writestr("bun-linux-x64/bun", "bun")
        (self.tmp / "ruff-source").mkdir()
        (self.tmp / "ruff-source" / "ruff").write_text("ruff")
        with tarfile.open(self.tmp / "ruff", "w:gz") as bundle:
            bundle.add(self.tmp / "ruff-source" / "ruff", "ruff-x86_64/ruff")
        with tarfile.open(self.tmp / "node", "w:xz") as bundle:
            for name in ("node", "npm", "npx"):
                bundle.add(self.tmp / "ruff-source" / "ruff", f"node-v1.0.0-linux-x64/bin/{name}")
        for tool in ("bun", "ruff", "node"):
            toolchain.install_artifact(tool, "1.0.0", self.tmp / tool, prefix)
        for name, content in {"bun": "bun", "bunx": "bun", "ruff": "ruff", "npm": "ruff"}.items():
            self.assertEqual((prefix / "bin" / name).read_text(), content)


class LockWriterTest(TemporaryCase):
    def setUp(self) -> None:
        super().setUp()
        self.inputs = self.file("inputs.json", INPUTS_BYTES)
        self.out = self.tmp / "toolchain.lock.json"
        self.amd64 = self.file("amd64", block(synthetic_report("linux/amd64")))
        self.arm64 = self.file("arm64", block(synthetic_report("linux/arm64")))

    def write_lock(self, *reports: str) -> tuple[int, str, str]:
        argv = ["--write-lock", "--inputs", self.inputs, "--out", str(self.out)]
        for report in reports:
            argv += ["--report", report]
        return self.call(*argv)

    def test_writes_a_valid_stable_lock(self) -> None:
        self.assertEqual(self.write_lock(self.amd64, self.arm64)[0], 0)
        first = self.out.read_bytes()
        toolchain.validate_lock(json.loads(first), INPUTS_BYTES)
        self.assertEqual(self.write_lock(self.arm64, self.amd64)[0], 0)
        self.assertEqual(self.out.read_bytes(), first)

    def test_refuses_bad_blocks_and_writes_nothing(self) -> None:
        good = block(synthetic_report("linux/amd64"))
        header, line = good.splitlines()
        other_inputs = synthetic_report("linux/amd64")
        other_inputs["inputsSha256"] = "0" * 64
        malformed = synthetic_report("linux/amd64")
        malformed["artifacts"]["bun"]["sha256"] = "XYZ"
        cases = {
            "tampered line": f"{header}\n{line.replace('1.0-1', '1.0-9')}\n",
            "wrong header hash": f"{header[:-64]}{'0' * 64}\n{line}\n",
            "wrong header": good.replace(" v1 ", " v2 "),
            "header platform": block(synthetic_report("linux/amd64"), "linux/arm64"),
            "mismatched inputs": block(other_inputs),
            "malformed checksum": block(malformed),
        }
        for label, content in cases.items():
            with self.subTest(label):
                code, _, err = self.write_lock(self.file("bad", content), self.arm64)
                self.assertEqual(code, 1, err)
                self.assertFalse(self.out.exists())
        for label, reports in {
            "repeated platform": (self.amd64, self.amd64),
            "missing platform": (self.amd64,),
        }.items():
            with self.subTest(label):
                code, _, err = self.write_lock(*reports)
                self.assertEqual(code, 1, err)
                self.assertIn(label, err)
                self.assertFalse(self.out.exists())

    def test_compare_reports_match_or_the_differing_key(self) -> None:
        lock = self.file("lock.json", synthetic_lock())
        report = synthetic_report("linux/arm64")
        argv = ("--compare", "--lock", lock, "--report")
        code, out, _ = self.call(*argv, self.file("report.json", report))
        self.assertEqual((code, out), (0, "MATCH linux/arm64\n"))
        report["apt"]["git"] = "9.9"
        code, out, err = self.call(*argv, self.file("report.json", report))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("MISMATCH apt.git", err)


class DevContainerConfigTest(unittest.TestCase):
    def test_contributor_configuration(self) -> None:
        path = ROOT / ".devcontainer" / "devcontainer.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        build = config.pop("build")
        self.assertEqual((path.parent / build["dockerfile"]).resolve(), BASE / "Dockerfile")
        self.assertEqual((path.parent / build["context"]).resolve(), BASE)
        # Exact equality: any mount, feature, extension, environment or extra hook is a change.
        self.assertEqual(
            config,
            {
                "name": "workflow",
                "containerUser": "vscode",
                "remoteUser": "vscode",
                "updateRemoteUserUID": True,
                "init": True,
                "runArgs": ["--cap-drop=ALL", "--security-opt=no-new-privileges"],
                "postCreateCommand": "scripts/dev/post-create",
                "waitFor": "postCreateCommand",
            },
        )


FAKE_TOOL = """#!{python}
import os, subprocess, sys, time
name = os.path.basename(sys.argv[0])
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join([name, *sys.argv[1:]]) + "\\n")
if name == "timeout":
    try:
        sys.exit(subprocess.run(sys.argv[2:], timeout=float(os.environ["FAKE_LIMIT"])).returncode)
    except subprocess.TimeoutExpired:
        sys.exit(124)
if os.environ.get("FAKE_NPM") == "hang":
    time.sleep(60)
sys.exit(1 if os.environ.get("FAKE_NPM") == "fail" else 0)
"""


class PostCreateTest(TemporaryCase):
    """The real scripts/dev/post-create with fake npm, bun and timeout on PATH."""

    def setUp(self) -> None:
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        exec_path = subprocess.run(
            ["git", "--exec-path"], capture_output=True, text=True, timeout=30, check=True
        ).stdout.strip()
        for name, target in {
            "git": str(Path(exec_path) / "git"),
            "python3": sys.executable,
            "bash": shutil.which("bash"),
        }.items():
            (self.bin / name).symlink_to(target)
        for name in ("npm", "bun", "timeout"):
            (self.bin / name).write_text(FAKE_TOOL.format(python=sys.executable))
            (self.bin / name).chmod(0o755)
        self.log = self.tmp / "log"
        self.env = {
            "PATH": str(self.bin),
            "HOME": str(self.tmp),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "FAKE_LOG": str(self.log),
            "FAKE_LIMIT": "30",
        }
        self.clone = self.tmp / "clone"
        self.clone.mkdir()
        self.git("init", "-q")
        (self.clone / "tracked").write_text("tracked\n")
        self.git("add", "--", "tracked")
        identity = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid")
        self.git(*identity, "-c", "commit.gpgsign=false", "commit", "-qm", "seed")

    def git(self, *args: str, check: bool = True) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.clone,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
            check=check,
        ).stdout

    def run_setup(self, *args: str, cwd: Path | None = None, **env: str):
        return subprocess.run(
            [str(POST_CREATE), *args],
            cwd=cwd or self.clone,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def state(self) -> tuple:
        return (
            (self.clone / ".git" / "config").read_bytes(),
            self.git("status", "--porcelain", "--untracked-files=all"),
            self.git("ls-files", "--stage"),
            self.git("for-each-ref"),
        )

    def test_usage(self) -> None:
        before = self.state()
        help_run = self.run_setup("--help")
        self.assertEqual(help_run.returncode, 0, help_run.stderr)
        self.assertIn("usage:", help_run.stdout)
        for args in (("extra",), ("--help", "extra")):
            result = self.run_setup(*args)
            self.assertEqual(result.returncode, 2)
            self.assertIn("usage:", result.stderr)
        self.assertEqual(self.state(), before)
        self.assertFalse(self.log.exists())

    def test_missing_tool_changes_nothing(self) -> None:
        before = self.state()
        for tool in ("git", "npm", "bun", "python3", "timeout"):
            with self.subTest(tool):
                path = self.bin / tool
                path.rename(self.tmp / "hidden")
                result = self.run_setup()
                (self.tmp / "hidden").rename(path)
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"{tool} is not on PATH", result.stderr)
                self.assertEqual(self.state(), before)
                self.assertFalse(self.log.exists())

    def test_non_clone_and_linked_worktree_are_refused(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        self.git("worktree", "add", "-q", "--detach", str(self.tmp / "linked"))
        before = self.state()
        for folder, message in (
            (plain, "not a usable Git clone"),
            (self.tmp / "linked", "not an ordinary clone"),
        ):
            with self.subTest(folder.name):
                result = self.run_setup(cwd=folder)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
        self.assertEqual(self.state(), before)
        self.assertFalse(self.log.exists())

    def test_failed_or_timed_out_install_leaves_git_settings_alone(self) -> None:
        before = self.state()
        for env in ({"FAKE_NPM": "fail"}, {"FAKE_NPM": "hang", "FAKE_LIMIT": "1"}):
            with self.subTest(**env):
                result = self.run_setup(**env)
                self.assertEqual(result.returncode, 1)
                self.assertIn("npm ci failed", result.stderr)
                self.assertEqual(self.state(), before)

    def test_sets_a_missing_hook_path_once(self) -> None:
        result = self.run_setup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ["timeout 600 npm ci", "npm ci"])
        self.assertEqual(self.git("config", "--local", "core.hooksPath"), ".githooks\n")
        self.assertEqual(self.git("config", "--get", "blame.ignoreRevsFile", check=False), "")
        before = self.state()
        again = self.run_setup()
        self.assertEqual((again.returncode, again.stderr), (0, ""))
        self.assertEqual(self.state(), before)

    def test_preserves_custom_settings(self) -> None:
        self.git("config", "core.hooksPath", "custom-hooks")
        self.git("config", "blame.ignoreRevsFile", "custom-revs")
        before = self.state()
        result = self.run_setup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("keeping your core.hooksPath 'custom-hooks'", result.stderr)
        self.assertEqual(self.state(), before)


STARTERS = ROOT / "templates" / "devcontainer"
PINNED_IMAGE = "registry.example.test:5000/workflow/base@sha256:" + "a" * 64


def load_module(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


starter = load_module(STARTERS / "check_starter.py")


class StarterTest(TemporaryCase):
    """Hermetic cases for the sibling and governance starters."""

    def git(self, repository: Path, *args: str) -> None:
        subprocess.run(
            ["git", "-C", str(repository), *args],
            env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
            capture_output=True,
            timeout=30,
            check=True,
        )

    def adopt(self, repository: Path) -> Path:
        self.git(repository, "init", "-q")
        self.git(repository, "add", "--", ".devcontainer", "scripts")
        return repository

    def spoke(self, name: str = "spoke", **options) -> Path:
        out = self.tmp / name
        starter.render(STARTERS / "spoke", PINNED_IMAGE, out, **options)
        return self.adopt(out)

    def run_checker(self, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", str(STARTERS / "check_starter.py"), *argv],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_governance_copies_the_base_recipe_exactly(self) -> None:
        folder = STARTERS / "governance" / ".devcontainer"
        recipe = [line[1:] for line in (BASE / ".dockerignore").read_text().split()[1:]]
        self.assertEqual({p.name for p in folder.iterdir()}, {*recipe, "devcontainer.json"})
        for name in recipe:
            with self.subTest(name):
                self.assertEqual((folder / name).read_bytes(), (BASE / name).read_bytes())
        for path in folder.iterdir():
            self.assertNotIn("ghcr.io", path.read_text(encoding="utf-8"), path.name)

    def test_rendered_and_local_starters_pass(self) -> None:
        for repository in (self.spoke(), self.spoke("child", dockerfile=True)):
            with self.subTest(repository.name):
                result = self.run_checker("check", str(repository))
                self.assertEqual(result.returncode, 0, result.stderr)
        governance = self.tmp / "governance"
        shutil.copytree(STARTERS / "governance", governance)
        starter.check(self.adopt(governance))

    def test_starter_hooks_are_executable_bash(self) -> None:
        for name in ("spoke", "governance"):
            hook = STARTERS / name / "scripts" / "dev" / "container-setup"
            with self.subTest(name):
                self.assertTrue(os.access(hook, os.X_OK))
                for argv, code in ((["--help"], 0), (["extra"], 2)):
                    result = subprocess.run(
                        [str(hook), *argv], capture_output=True, timeout=30, check=False
                    )
                    self.assertEqual(result.returncode, code)

    def test_floating_and_unresolved_references_are_refused(self) -> None:
        repository = self.spoke()
        config = repository / ".devcontainer" / "devcontainer.json"
        original = config.read_text(encoding="utf-8")
        for reference in (
            "registry.example.test/workflow/base:latest",
            "registry.example.test/workflow/base:v1@sha256:" + "a" * 64,
            "registry.example.test/workflow/base@sha256:" + "A" * 64,
            "base@sha256:" + "a" * 64,
            starter.PLACEHOLDER,
        ):
            with self.subTest(reference):
                config.write_text(original.replace(PINNED_IMAGE, reference), encoding="utf-8")
                result = self.run_checker("check", str(repository))
                self.assertEqual(result.returncode, 1)
                self.assertIn("floating or unresolved", result.stderr)
                with self.assertRaises(starter.Refused):
                    starter.render(STARTERS / "spoke", reference, self.tmp / "refused")
        self.assertFalse((self.tmp / "refused").exists())

    def test_floating_from_is_refused(self) -> None:
        repository = self.spoke(dockerfile=True)
        dockerfile = repository / ".devcontainer" / "Dockerfile"
        for line in ("FROM debian:trixie-slim", f"FROM {starter.PLACEHOLDER}", "FROM ${BASE}"):
            with self.subTest(line):
                dockerfile.write_text(line + "\n", encoding="utf-8")
                with self.assertRaisesRegex(starter.Refused, "not pinned by digest"):
                    starter.check(repository)

    def test_unsafe_settings_and_untracked_hooks_are_refused(self) -> None:
        repository = self.spoke()
        path = repository / ".devcontainer" / "devcontainer.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        (repository / "untracked-hook").write_text("#!/bin/sh\n")
        cases = {
            "mounts": {"mounts": ["source=/var/run/docker.sock,target=/s,type=bind"]},
            "host hook": {"initializeCommand": "scripts/dev/container-setup"},
            "host environment": {"name": "${localEnv:TOKEN}"},
            "privileged run argument": {"runArgs": [*original["runArgs"], "--privileged"]},
            "root user": {"remoteUser": "root"},
            "untracked hook": {"postCreateCommand": "untracked-hook"},
            "shell command": {"postCreateCommand": "curl example.test | sh"},
            "escaping hook": {"postCreateCommand": "../outside"},
            "absolute hook": {"postCreateCommand": "/bin/true"},
            "image and build": {"build": {"dockerfile": "Dockerfile"}},
        }
        for label, change in cases.items():
            with self.subTest(label):
                path.write_text(json.dumps({**original, **change}), encoding="utf-8")
                with self.assertRaises(starter.Refused):
                    starter.check(repository)

    def test_preview_port_settings(self) -> None:
        repository = self.spoke()
        path = repository / ".devcontainer" / "devcontainer.json"
        original = json.loads(path.read_text(encoding="utf-8"))

        def write(change: dict) -> None:
            path.write_text(json.dumps({**original, **change}), encoding="utf-8")

        actions = ("notify", "openBrowser", "openBrowserOnce", "openPreview", "silent", "ignore")
        ports = list(range(1, len(actions))) + [65535]
        accepted = (
            {
                "forwardPorts": [5173, 6006],
                "portsAttributes": {
                    "5173": {"label": "App", "onAutoForward": "openBrowser"},
                    "6006": {"label": "s" * 64, "onAutoForward": "silent"},
                },
            },
            {
                "forwardPorts": ports,
                "portsAttributes": {
                    str(port): {"onAutoForward": action} for port, action in zip(ports, actions)
                },
            },
        )
        for change in accepted:
            write(change)
            result = self.run_checker("check", str(repository))
            self.assertEqual(result.returncode, 0, result.stderr)

        def attributes(value: object, port: str = "5173") -> dict:
            return {"forwardPorts": [5173], "portsAttributes": {port: value}}

        refused = [
            ("forwardPorts", {"forwardPorts": value})
            for value in (
                [0],
                [65536],
                [True],
                [5173.0],
                ["5173"],
                ["127.0.0.1:5173"],
                [5173, 5173],
                [],
                5173,
            )
        ]
        refused += [
            ("portsAttributes", {"portsAttributes": []}),
            ("portsAttributes.5173", {"portsAttributes": {"5173": {}}}),
            ("portsAttributes.6006", attributes({}, "6006")),
            ("portsAttributes.05173", attributes({}, "05173")),
            ("portsAttributes.5173", attributes("App")),
            ("portsAttributes.5173.protocol", attributes({"protocol": "https"})),
            ("portsAttributes.5173.nested", attributes({"nested": {"label": "App"}})),
            ("portsAttributes.5173.label", attributes({"label": {"text": "App"}})),
            ("portsAttributes.5173.label", attributes({"label": ""})),
            ("portsAttributes.5173.label", attributes({"label": "a" * 65})),
            ("portsAttributes.5173.label", attributes({"label": "App\n"})),
            ("portsAttributes.5173.onAutoForward", attributes({"onAutoForward": "open"})),
            ("portsAttributes.5173.onAutoForward", attributes({"onAutoForward": ["notify"]})),
            ("hostRequirements", {"hostRequirements": {"cpus": 4}}),
        ]
        for key, change in refused:
            with self.subTest(change=change):
                write(change)
                with self.assertRaisesRegex(starter.Refused, re.escape(key)):
                    starter.check(repository)

    def test_usage_errors_exit_two(self) -> None:
        for argv in ((), ("render",), ("check",), ("unknown",)):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_checker(*argv).returncode, 2)
        self.assertEqual(self.run_checker("--help").returncode, 0)

    def test_fixture_index_lists_both_platforms(self) -> None:
        driver = load_module(STARTERS / "fixtures" / "adoption.py")
        manifest = ("application/vnd.oci.image.manifest.v1+json", "sha256:" + "b" * 64, 7)
        index = json.loads(driver.oci_index({"arm64": manifest, "amd64": manifest}))
        self.assertEqual(index["mediaType"], "application/vnd.oci.image.index.v1+json")
        self.assertEqual(
            [entry["platform"]["architecture"] for entry in index["manifests"]], ["amd64", "arm64"]
        )


STUB_INSTALLER = """import os, sys
from pathlib import Path

with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(["install-workflow.py", *sys.argv[1:]]) + "\\n")
Path(".workflow").mkdir(exist_ok=True)
Path(".workflow/marker").write_text("installed\\n")
print("stub installer output", file=sys.stderr)
sys.exit(int(os.environ.get("FAKE_INSTALL_STATUS", "0")))
"""


class SpokeSetupTest(TemporaryCase):
    """The real spoke starter hook in a temporary clone, with fake bun, npm and timeout."""

    HOOK = STARTERS / "spoke" / "scripts" / "dev" / "container-setup"
    INSTALL = [
        "timeout 600 bun install --frozen-lockfile",
        "bun install --frozen-lockfile",
    ]
    SKIP = (
        "container-setup: workflow install skipped, HEAD is not on local main; to install, "
        "run from a checkout of main: python3 scripts/dev/install-workflow.py install\n"
    )

    def setUp(self) -> None:
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        exec_path = subprocess.run(
            ["git", "--exec-path"], capture_output=True, text=True, timeout=30, check=True
        ).stdout.strip()
        for name, target in {
            "git": str(Path(exec_path) / "git"),
            "python3": sys.executable,
            "bash": shutil.which("bash"),
        }.items():
            (self.bin / name).symlink_to(target)
        for name in ("npm", "bun", "timeout"):
            (self.bin / name).write_text(FAKE_TOOL.format(python=sys.executable))
            (self.bin / name).chmod(0o755)
        self.log = self.tmp / "log"
        self.env = {
            "PATH": str(self.bin),
            "HOME": str(self.tmp),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "FAKE_LOG": str(self.log),
            "FAKE_LIMIT": "30",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.clone = self.tmp / "clone"

    def git(self, *args: str) -> str:
        identity = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid")
        return subprocess.run(
            ["git", *identity, "-c", "commit.gpgsign=false", *args],
            cwd=self.clone,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        ).stdout

    def clone_with(self, *names: str) -> None:
        files = {
            ".gitignore": ".workflow/\n",
            "scripts/dev/install-workflow.py": STUB_INSTALLER,
            "bun.lock": "{}\n",
            "package-lock.json": "{}\n",
            "scripts/dev/workflow.lock.json": "{}\n",
        }
        for name in (".gitignore", "scripts/dev/install-workflow.py", *names):
            path = self.clone / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(files[name])
        self.git("init", "-q", "--initial-branch=main")
        self.git("add", "--", ".")
        self.git("commit", "-qm", "seed")

    def run_hook(self, **env: str) -> subprocess.CompletedProcess:
        self.log.unlink(missing_ok=True)
        return subprocess.run(
            [str(self.HOOK)],
            cwd=self.clone,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def state(self) -> tuple:
        return (
            self.git("status", "--porcelain", "--untracked-files=all"),
            self.git("ls-files", "--stage"),
            self.git("for-each-ref"),
            self.git("symbolic-ref", "HEAD"),
        )

    def test_main_installs_dependencies_then_the_workflow(self) -> None:
        self.clone_with("bun.lock", "package-lock.json", "scripts/dev/workflow.lock.json")
        before = self.state()
        for _ in range(2):
            result = self.run_hook()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.calls(), [*self.INSTALL, "install-workflow.py install"])
            self.assertEqual(self.state(), before)
        self.assertTrue((self.clone / ".workflow" / "marker").is_file())

    def test_installer_refusal_fails_setup_with_its_status(self) -> None:
        self.clone_with("bun.lock", "scripts/dev/workflow.lock.json")
        for status in (1, 2):
            with self.subTest(status):
                result = self.run_hook(FAKE_INSTALL_STATUS=str(status))
                self.assertEqual(result.returncode, status)
                self.assertEqual(
                    result.stderr.splitlines(),
                    [
                        "stub installer output",
                        f"container-setup: workflow install failed (exit {status}); fix the lock "
                        "or network access and rebuild, or use the native route in README",
                    ],
                )

    def test_failed_dependency_install_stops_before_the_installer(self) -> None:
        self.clone_with("bun.lock", "scripts/dev/workflow.lock.json")
        for env in ({"FAKE_NPM": "fail"}, {"FAKE_NPM": "hang", "FAKE_LIMIT": "1"}):
            with self.subTest(**env):
                result = self.run_hook(**env)
                self.assertEqual(result.returncode, 1)
                self.assertIn(
                    "bun install --frozen-lockfile failed or exceeded 600 seconds", result.stderr
                )
                self.assertNotIn("install-workflow.py install", self.calls())
                self.assertFalse((self.clone / ".workflow").exists())

    def test_away_from_local_main_the_installer_is_skipped(self) -> None:
        self.clone_with("bun.lock", "scripts/dev/workflow.lock.json")

        def check(label: str) -> None:
            with self.subTest(label):
                before = sorted(path.name for path in self.clone.glob(".workflow/*"))
                result = self.run_hook()
                self.assertEqual((result.returncode, result.stderr), (0, self.SKIP))
                self.assertEqual(self.calls(), self.INSTALL)
                self.assertEqual(
                    sorted(path.name for path in self.clone.glob(".workflow/*")), before
                )

        self.git("switch", "-q", "-c", "feature")
        check("another branch without an install")
        self.assertFalse((self.clone / ".workflow").exists())
        (self.clone / ".workflow").mkdir()
        (self.clone / ".workflow" / "earlier").write_text("earlier\n")
        check("another branch")
        self.git("switch", "-q", "--detach", "main")
        check("detached at main")
        self.git("commit", "-qm", "later", "--allow-empty")
        check("detached elsewhere")
        self.git("switch", "-q", "feature")
        self.git("branch", "-q", "-D", "main")
        check("no local main")
        shutil.rmtree(self.clone / ".workflow")
        check("no local main and no install")
        self.assertFalse((self.clone / ".workflow").exists())

    def test_without_the_tracked_locks_setup_is_as_before(self) -> None:
        self.clone_with("package-lock.json")
        # An untracked workflow lock or Bun lock is not the repository's pin.
        (self.clone / "bun.lock").write_text("{}\n")
        (self.clone / "scripts" / "dev" / "workflow.lock.json").write_text("{}\n")
        result = self.run_hook()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.calls(), ["timeout 600 npm ci", "npm ci"])


DESKTOP = ROOT / "scripts" / "dev" / "desktop"
DESKTOP_IMAGE = ROOT / "devcontainer" / "desktop"

FAKE_DOCKER = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
store = os.environ["FAKE_STATE"]
try:
    with open(store) as handle:
        state = set(json.load(handle))
except FileNotFoundError:
    state = set()

def save():
    with open(store, "w") as handle:
        json.dump(sorted(state), handle)

def finish(step):
    if os.environ.get("FAKE_HANG") == step:
        open(store + ".hanging", "w").close()
        time.sleep(60)
    if os.environ.get("FAKE_FAIL") == step:
        sys.exit("fake docker: " + step + " failed")
    sys.exit(0)

verb = args[0]
if verb == "context":
    print("unix:///var/run/docker.sock")
elif verb == "version":
    print(os.environ.get("FAKE_VERSION", "28.0.4"))
elif verb in ("volume", "network", "container") and args[1] == "inspect":
    sys.exit(0 if verb + ":" + args[2] in state else 1)
elif verb in ("volume", "network") and args[1] == "create":
    state.add(verb + ":" + args[-1])
    save()
elif verb in ("volume", "network", "container") and args[1] == "rm":
    state.discard(verb + ":" + args[-1])
    save()
elif verb == "rm":
    state.discard("container:" + args[-1])
    save()
elif verb == "run":
    state.add("container:" + args[args.index("--name") + 1])
    save()
    with open(store + ".publish", "w") as handle:
        handle.write(args[args.index("--publish") + 1])
elif verb == "inspect" and "State.Running" in args[2]:
    print("true")
elif verb == "inspect":
    with open(store + ".publish") as handle:
        host, port, inner = handle.read().split(":")
    host = os.environ.get("FAKE_HOST_IP", host)
    print(json.dumps({{inner + "/tcp": [{{"HostIp": host, "HostPort": port}}]}}))
elif verb == "exec" and args[2] == "cat":
    print("ssh-ed25519 AAAAhostkey workflow-desktop")
elif verb == "exec" and args[2] == "ssh-keygen":
    print("256 SHA256:fakefingerprint workflow-desktop (ED25519)")
finish(verb)
"""


def load_script(path: Path):
    """Load an extensionless script as a module without running it."""
    loader = importlib.machinery.SourceFileLoader(path.name.replace("-", "_"), str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def synthetic_public_key() -> str:
    kind = b"ssh-ed25519"
    body = len(kind).to_bytes(4, "big") + kind + (32).to_bytes(4, "big") + bytes(32)
    return f"ssh-ed25519 {base64.b64encode(body).decode()} fixture@example.invalid\n"


class DesktopTest(TemporaryCase):
    """The real scripts/dev/desktop with a fake docker on PATH."""

    def setUp(self) -> None:
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "docker").write_text(FAKE_DOCKER.format(python=sys.executable))
        (self.bin / "docker").chmod(0o755)
        (self.tmp / "home").mkdir()
        self.clone = self.tmp / "workflow"
        (self.clone / ".git").mkdir(parents=True)
        self.key = self.file("key.pub", synthetic_public_key())
        self.log = self.tmp / "log"
        self.store = self.tmp / "state.json"
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.tmp / "home"),
            "FAKE_LOG": str(self.log),
            "FAKE_STATE": str(self.store),
        }
        self.up = ("up", "--workspace", str(self.clone), "--public-key", self.key)

    def run_desktop(self, *argv: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-B", str(DESKTOP), *argv],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def resources(self) -> list[str]:
        return json.loads(self.store.read_text()) if self.store.exists() else []

    def test_loading_the_module_does_nothing(self) -> None:
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("child started")):
            load_script(DESKTOP)

    def test_usage_errors_make_no_docker_call(self) -> None:
        self.assertEqual(self.run_desktop("--help").returncode, 0)
        for argv in (
            (),
            ("up", "--workspace", str(self.clone)),
            ("up", "--public-key", self.key),
            (*self.up, "--unknown"),
            (*self.up, "--port", "80"),
            (*self.up, "--port", "65536"),
            (*self.up, "--port", "ssh"),
            ("down",),
        ):
            with self.subTest(argv=argv):
                result = self.run_desktop(*argv)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("usage:", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_refusals_create_nothing(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        (self.tmp / "home" / ".git").mkdir()
        # Assembled here so that no private-key marker is committed.
        marker = " ".join(("OPENSSH", "PRIVATE", "KEY"))
        private = self.file("private", f"-----BEGIN {marker}-----\nabc\n")
        base = ("up", "--public-key", self.key, "--workspace")
        cases = (
            ("only a local Docker daemon", self.up, {"DOCKER_HOST": "tcp://192.0.2.1:2375"}),
            ("Docker Engine 28 or newer", self.up, {"FAKE_VERSION": "27.5.1"}),
            ("not an ordinary clone", (*base, str(plain)), {}),
            ("home directory", (*base, str(self.tmp / "home")), {}),
            ("public key", (*self.up[:3], "--public-key", private), {}),
            ("cannot read", (*self.up[:3], "--public-key", str(self.tmp / "absent")), {}),
        )
        for message, argv, env in cases:
            with self.subTest(message):
                result = self.run_desktop(*argv, **env)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.resources(), [])

    def test_up_prints_the_fingerprint_and_alias_and_down_keeps_volumes(self) -> None:
        result = self.run_desktop(*self.up, "--port", "42310", "--persist-account-state")
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in (
            "Host key fingerprint: SHA256:fakefingerprint",
            "Host dc-workflow",
            "  Port 42310",
            "  IdentitiesOnly yes",
            "  ForwardAgent no",
            "  StrictHostKeyChecking yes",
            "dc-workflow ssh-ed25519 AAAAhostkey",
        ):
            self.assertIn(f"{line}\n", result.stdout)
        run = next(call for call in self.calls() if call.startswith("run "))
        for argument in (
            "--publish 127.0.0.1:42310:2222",
            "--cap-drop ALL",
            "--security-opt no-new-privileges",
            f"type=bind,source={self.clone.resolve()},target=/workspaces/workflow",
            f"target={CONTAINER_HOME}",
        ):
            self.assertIn(argument, run)
        self.assertEqual(re.findall(r"type=bind", run), ["type=bind"])
        self.assertNotIn("--privileged", run)
        network = next(call for call in self.calls() if call.startswith("network create"))
        self.assertIn("com.docker.network.bridge.gateway_mode_ipv4=nat", network)

        again = self.run_desktop(*self.up)
        self.assertEqual(again.returncode, 1)
        self.assertIn("already exists", again.stderr)

        stopped = self.run_desktop("down", "--workspace", str(self.clone))
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        self.assertEqual(
            sorted(name.split(":")[0] for name in self.resources()), ["volume", "volume"]
        )

    def test_a_wildcard_binding_is_refused_and_removed(self) -> None:
        result = self.run_desktop(*self.up, FAKE_HOST_IP="0.0.0.0")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("unsafe port binding", result.stderr)
        self.assertEqual(self.resources(), [])

    def host_key_volume(self) -> str:
        """Create a host-key volume that existed before the invocation under test."""
        name = load_script(DESKTOP).names(self.clone.resolve())["hostkey"]
        self.store.write_text(json.dumps([f"volume:{name}"]))
        return f"volume:{name}"

    def test_a_failed_start_removes_only_what_it_created(self) -> None:
        kept = self.host_key_volume()
        result = self.run_desktop(*self.up, "--persist-account-state", FAKE_FAIL="run")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.resources(), [kept])

    def test_a_timed_out_child_removes_only_what_it_created(self) -> None:
        kept = self.host_key_volume()
        desktop = load_script(DESKTOP)
        desktop.TIMEOUT = 2
        err = io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, "FAKE_HANG": "run"}, clear=True):
            with contextlib.redirect_stderr(err):
                code = desktop.main([*self.up])
        self.assertEqual(code, 1)
        self.assertIn("docker run timed out", err.getvalue())
        self.assertEqual(self.resources(), [kept])

    def test_an_interrupt_removes_only_what_it_created(self) -> None:
        kept = self.host_key_volume()
        process = subprocess.Popen(
            [sys.executable, "-B", str(DESKTOP), *self.up],
            env={**self.env, "FAKE_HANG": "run"},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(process.kill)
        hanging = Path(f"{self.store}.hanging")
        deadline = time.monotonic() + 30
        while not hanging.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(hanging.exists())
        process.send_signal(signal.SIGINT)
        _, stderr = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 1, stderr)
        self.assertIn("interrupted", stderr)
        self.assertEqual(self.resources(), [kept])

    def test_server_configuration(self) -> None:
        text = (DESKTOP_IMAGE / "sshd_config").read_text(encoding="utf-8")
        settings = dict(line.split(None, 1) for line in text.splitlines() if line[:1].isupper())
        for key, value in {
            "Port": "2222",
            "AllowUsers": "vscode",
            "PermitRootLogin": "no",
            "AuthenticationMethods": "publickey",
            "PasswordAuthentication": "no",
            "KbdInteractiveAuthentication": "no",
            "DisableForwarding": "yes",
            "AllowAgentForwarding": "no",
            "AllowTcpForwarding": "no",
            "X11Forwarding": "no",
            "Subsystem": "sftp internal-sftp",
        }.items():
            with self.subTest(key):
                self.assertEqual(settings.get(key), value)
        ignored = (DESKTOP_IMAGE / ".dockerignore").read_text(encoding="utf-8").split()
        self.assertEqual(ignored[0], "*")
        self.assertEqual(
            {name[1:] for name in ignored[1:]}, {p.name for p in DESKTOP_IMAGE.iterdir()}
        )


UNATTENDED = ROOT / "scripts" / "dev" / "unattended"
UNATTENDED_IMAGE = ROOT / "devcontainer" / "unattended"
# The launcher requires Linux; present it as such to the real entry point on any test host.
AS_LINUX = (
    "import runpy, subprocess, sys; sys.platform = 'linux'; sys.argv = sys.argv[1:]; "
    "runpy.run_path(sys.argv[0], run_name='__main__')"
)

FAKE_RUNNER_DOCKER = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
store = os.environ["FAKE_STATE"]

def resources():
    try:
        with open(store) as handle:
            return set(json.load(handle))
    except FileNotFoundError:
        return set()

def keep(add=None, remove=None):
    state = resources()
    state.add(add) if add else state.discard(remove)
    with open(store, "w") as handle:
        json.dump(sorted(state), handle)

def finish(step, code=0):
    if os.environ.get("FAKE_HANG") == step:
        open(store + ".hanging", "w").close()
        time.sleep(60)
    if os.environ.get("FAKE_FAIL") == step:
        sys.exit("fake docker: " + step + " failed")
    sys.exit(code)

verb = args[0]
if verb == "context":
    print("unix:///var/run/docker.sock")
elif verb == "version":
    print(os.environ.get("FAKE_VERSION", "28.0.4"))
elif verb == "compose" and "up" in args:
    keep(add="compose:" + args[2])
    finish("up")
elif verb == "compose" and "down" in args:
    keep(remove="compose:" + args[2])
elif verb == "volume" and args[1] == "create":
    keep(add="volume:" + args[-1])
elif verb == "volume" and args[1] == "rm":
    keep(remove="volume:" + args[-1])
elif verb == "rm":
    keep(remove="container:" + args[-1])
elif verb == "run":
    name = args[args.index("--name") + 1]
    role = name.rsplit("-", 1)[1]
    keep(add="container:" + name)
    if role == "stage":
        sys.stdin.buffer.read()
    if role == "workload" and "--interactive" in args:
        with open(store + ".stdin", "wb") as handle:
            handle.write(sys.stdin.buffer.read())
        print("the workload printed " + open(store + ".stdin").read(), flush=True)
    elif role == "workload":
        print(os.environ.get("FAKE_PROBES", ""), flush=True)
    if role == "export":
        print("diff --git a/README.md b/README.md", flush=True)
    if os.environ.get("FAKE_HANG") != role:
        keep(remove="container:" + name)
    finish(role, int(os.environ.get("FAKE_EXIT", "0")) if role == "workload" else 0)
finish(verb)
"""


class UnattendedTest(TemporaryCase):
    """The real scripts/dev/unattended with a fake docker on PATH."""

    def setUp(self) -> None:
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "docker").write_text(FAKE_RUNNER_DOCKER.format(python=sys.executable))
        (self.bin / "docker").chmod(0o755)
        (self.tmp / "home").mkdir()
        self.bundle = self.file("reviewed.bundle", "synthetic bundle\n")
        self.log = self.tmp / "log"
        self.store = self.tmp / "state.json"
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.tmp / "home"),
            # The launcher builds its synthetic bundle in a temporary directory.
            "TMPDIR": str(self.tmp),
            "FAKE_LOG": str(self.log),
            "FAKE_STATE": str(self.store),
        }
        self.start = ("run", "--bundle", self.bundle, "--commit", "a" * 40)

    def command(self, *argv: str) -> list[str]:
        return [sys.executable, "-B", "-c", AS_LINUX, str(UNATTENDED), *argv]

    def run_unattended(self, *argv: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            self.command(*argv),
            env={**self.env, **env},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def resources(self) -> list[str]:
        return json.loads(self.store.read_text()) if self.store.exists() else []

    def workload_call(self) -> str:
        return next(c for c in self.calls() if c.startswith("run ") and "-workload " in c)

    def assert_nothing_left(self) -> None:
        self.assertEqual(self.resources(), [])
        self.assertEqual(list(self.tmp.glob(".patch-*")), [])

    def test_loading_the_module_does_nothing(self) -> None:
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("child started")):
            load_script(UNATTENDED)

    def test_usage_errors_make_no_docker_call(self) -> None:
        self.assertEqual(self.run_unattended("--help").returncode, 0)
        existing = self.file("existing.patch", "kept\n")
        secret = self.file("secret", "value\n")
        out = str(self.tmp / "new.patch")
        for argv in (
            (),
            ("run", "--commit", "a" * 40, "--", "true"),
            ("run", "--bundle", self.bundle, "--", "true"),
            self.start,
            (*self.start, "--"),
            ("run", "--bundle", self.bundle, "--commit", "a" * 12, "--", "true"),
            (*self.start, "--secret-file", secret, "--patch-out", out, "--", "true"),
            (*self.start, "--patch-out", existing, "--", "true"),
            ("verify-egress", "--", "true"),
        ):
            with self.subTest(argv=argv):
                result = self.run_unattended(*argv)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("usage:", result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(Path(existing).read_text(), "kept\n")

    def test_the_workload_status_is_returned_and_its_arguments_pass_unread(self) -> None:
        result = self.run_unattended(*self.start, "--", "--help", "--", "x", FAKE_EXIT="3")
        self.assertEqual(result.returncode, 3, result.stderr)
        call = self.workload_call()
        self.assertTrue(call.endswith("workflow-unattended:local --help -- x"), call)
        for argument in (
            "--user vscode",
            "--cap-drop ALL",
            "--security-opt no-new-privileges",
            "--log-driver none",
            "--network container:workflow-unattended-",
            "--env HTTPS_PROXY=http://10.213.",
        ):
            self.assertIn(argument, call)
        for forbidden in ("type=bind", "docker.sock", "--publish", "--privileged"):
            self.assertNotIn(forbidden, "\n".join(self.calls()))
        self.assert_nothing_left()

    def test_launcher_failures_exit_125_before_the_workload(self) -> None:
        cases = {
            "bundle or commit verification": {"FAKE_FAIL": "stage"},
            "guard or proxy readiness": {"FAKE_FAIL": "up"},
            "old Engine": {"FAKE_VERSION": "27.5.1"},
            "remote daemon": {"DOCKER_HOST": "tcp://192.0.2.1:2375"},
        }
        for label, env in cases.items():
            with self.subTest(label):
                self.log.unlink(missing_ok=True)
                result = self.run_unattended(*self.start, "--", "true", **env)
                self.assertEqual(result.returncode, 125, result.stderr)
                self.assertNotIn("-workload ", "\n".join(self.calls()))
                self.assert_nothing_left()

    def test_a_credential_arrives_on_stdin_and_its_output_is_suppressed(self) -> None:
        sentinel = "synthetic-sentinel-0123456789"
        secret = self.file("secret", sentinel)
        result = self.run_unattended(*self.start, "--secret-file", secret, "--", "true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(f"{self.store}.stdin").read_text(), sentinel)
        self.assertNotIn(sentinel, result.stdout + result.stderr + "\n".join(self.calls()))
        self.assertIn("--tmpfs /run/workflow-secret:", self.workload_call())
        self.assert_nothing_left()

    def test_a_patch_is_exported_to_a_new_file_only(self) -> None:
        out = self.tmp / "new.patch"
        result = self.run_unattended(*self.start, "--patch-out", str(out), "--", "true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(out.read_text().startswith("diff --git"))
        export = next(c for c in self.calls() if "-export " in c and c.startswith("run "))
        self.assertIn("--network none", export)
        self.assert_nothing_left()

    def test_a_failed_export_leaves_no_partial_patch(self) -> None:
        out = self.tmp / "new.patch"
        result = self.run_unattended(
            *self.start, "--patch-out", str(out), "--", "true", FAKE_FAIL="export"
        )
        self.assertEqual(result.returncode, 125, result.stderr)
        self.assertFalse(out.exists())
        self.assert_nothing_left()

    def test_a_workload_over_its_limit_is_removed(self) -> None:
        unattended = load_script(UNATTENDED)
        config = {**unattended.load_config(), "workloadTimeoutSeconds": 2}
        unattended.load_config = lambda: config
        out = self.tmp / "new.patch"
        err = io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, "FAKE_HANG": "workload"}, clear=True):
            with mock.patch.object(sys, "platform", "linux"), contextlib.redirect_stderr(err):
                code = unattended.main([*self.start, "--patch-out", str(out), "--", "true"])
        self.assertEqual(code, 125)
        self.assertIn("docker run timed out", err.getvalue())
        self.assertFalse(out.exists())
        self.assert_nothing_left()

    def test_an_interrupt_or_termination_removes_the_run(self) -> None:
        secret = self.file("secret", "value")
        for number, extra in (
            (signal.SIGINT, ("--secret-file", secret)),
            (signal.SIGTERM, ("--patch-out", str(self.tmp / "new.patch"))),
        ):
            with self.subTest(number.name):
                hanging = Path(f"{self.store}.hanging")
                hanging.unlink(missing_ok=True)
                process = subprocess.Popen(
                    self.command(*self.start, *extra, "--", "true"),
                    env={**self.env, "FAKE_HANG": "workload"},
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                self.addCleanup(process.kill)
                deadline = time.monotonic() + 30
                while not hanging.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(hanging.exists())
                process.send_signal(number)
                _, stderr = process.communicate(timeout=30)
                self.assertEqual(process.returncode, 125, stderr)
                self.assertIn("interrupted", stderr)
                self.assertFalse((self.tmp / "new.patch").exists())
                self.assert_nothing_left()

    def test_verify_egress_reports_every_probe_and_fails_a_missing_one(self) -> None:
        probes = load_script(UNATTENDED).PROBES
        complete = "\n".join(f"PASS {name}" for name in probes)
        for label, lines, verdict, code in (
            ("complete", complete, "PASS", 0),
            ("missing", "\n".join(complete.split("\n")[1:]), "FAIL", 1),
            ("failed", complete.replace("PASS loopback", "FAIL loopback"), "FAIL", 1),
        ):
            with self.subTest(label):
                result = self.run_unattended("verify-egress", FAKE_PROBES=lines)
                self.assertEqual(result.returncode, code, result.stderr)
                printed = result.stdout.splitlines()
                self.assertEqual([line.split()[1] for line in printed[:-1]], list(probes))
                self.assertEqual(printed[-1], f"RESULT {verdict}")
                self.assert_nothing_left()

    def test_the_launcher_expects_the_probes_the_image_runs(self) -> None:
        probe = load_script(UNATTENDED_IMAGE / "probe.py")
        self.assertEqual(load_script(UNATTENDED).PROBES, tuple(probe.PROBES))

    def test_the_proxy_allows_only_reviewed_names_on_443(self) -> None:
        proxy = load_script(UNATTENDED_IMAGE / "proxy.py")
        config = json.loads((UNATTENDED_IMAGE / "config.json").read_text(encoding="utf-8"))
        allowed = config["allowedHosts"]
        self.assertEqual(
            allowed,
            ["api.anthropic.com", "api.openai.com", "generativelanguage.googleapis.com"],
        )
        head = b"CONNECT API.openai.com:443 HTTP/1.1\r\n\r\n"
        self.assertEqual(proxy.allowed_host(head, allowed), "api.openai.com")
        for line in (
            "GET http://api.openai.com/ HTTP/1.1",
            "CONNECT api.openai.com HTTP/1.1",
            "CONNECT api.openai.com:80 HTTP/1.1",
            "CONNECT user@api.openai.com:443 HTTP/1.1",
            "CONNECT api.openai.com.:443 HTTP/1.1",
            "CONNECT example.com:443 HTTP/1.1",
            "CONNECT 1.1.1.1:443 HTTP/1.1",
            "CONNECT [2606:4700:4700::1111]:443 HTTP/1.1",
        ):
            with self.subTest(line), self.assertRaises(proxy.Denied):
                proxy.allowed_host(f"{line}\r\n\r\n".encode(), allowed)

    def test_the_proxy_refuses_any_answer_that_is_not_public(self) -> None:
        proxy = load_script(UNATTENDED_IMAGE / "proxy.py")

        def answers(*addresses: str):
            return lambda *_args, **_kwargs: [(None, None, None, "", (a, 443)) for a in addresses]

        public = ("1.1.1.1", "2606:4700:4700::1111")
        self.assertEqual(proxy.public_addresses("api.openai.com", answers(*public)), list(public))
        for address in (
            "10.0.0.1",
            "172.17.0.1",
            "192.168.1.1",
            "127.0.0.1",
            "169.254.169.254",
            "100.64.0.1",
            "224.0.0.1",
            "0.0.0.0",
            "::1",
            "fe80::1",
            "fd00::1",
            "::ffff:10.0.0.1",
        ):
            for found in ((address,), (public[0], address)):
                with self.subTest(found=found), self.assertRaises(proxy.Denied):
                    proxy.public_addresses("api.openai.com", answers(*found))

    def test_the_guard_and_compose_files_keep_the_restrictions(self) -> None:
        guard = (UNATTENDED_IMAGE / "guard.sh").read_text(encoding="utf-8")
        for table in ("table ip workflow_v4", "table ip6 workflow_v6"):
            self.assertIn(table, guard)
        self.assertEqual(guard.count("policy drop;"), 2)
        self.assertLess(guard.index("127.0.0.11 drop"), guard.index('oifname "lo" accept'))
        self.assertIn("--bounding-set=-all", guard)
        compose = (UNATTENDED_IMAGE / "compose.yaml").read_text(encoding="utf-8")
        self.assertIn("internal: true", compose)
        for word in ("ports:", "volumes:", "privileged", "docker.sock", "network_mode: host"):
            self.assertNotIn(word, compose)
        ignored = (UNATTENDED_IMAGE / ".dockerignore").read_text(encoding="utf-8").split()
        self.assertEqual(ignored[0], "*")
        self.assertEqual(
            {name[1:] for name in ignored[1:]},
            {p.name for p in UNATTENDED_IMAGE.iterdir()} - {"compose.yaml"},
        )


legacy = load_module(STARTERS / "fixtures" / "legacy.py")

# Stand-ins for the container client. `up` does what post-create does and records the
# container environment; `exec` runs the command in the workspace with that environment.
LEGACY_NPX = """#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path

args = sys.argv[sys.argv.index("@devcontainers/cli@0.89.0") + 1:]
command, workspace = args[0], Path(args[2])
state = Path(os.environ["FAKE_STATE"])
if command == "up":
    config = json.loads((workspace / ".devcontainer/devcontainer.json").read_text())
    state.write_text(json.dumps(config.get("containerEnv", {})))
    subprocess.run(["git", "-C", str(workspace), "config", "core.hooksPath", ".githooks"], check=True)
    prettier = workspace / "node_modules/.bin/prettier"
    prettier.parent.mkdir(parents=True, exist_ok=True)
    prettier.write_text("#!/bin/sh\\nexit 0\\n")
    prettier.chmod(0o755)
    sys.exit(0)
env = {**os.environ, **json.loads(state.read_text()), "HOME": os.environ["FAKE_HOME"]}
sys.exit(subprocess.run(args[3:], cwd=workspace, env=env).returncode)
"""
# `bun run verify` would run this suite again; every other wrapper is the real one.
LEGACY_BUN = """#!/usr/bin/env python3
import os, sys

if sys.argv[1:] == ["run", "verify"]:
    with open(os.environ["FAKE_VERIFIES"], "a") as log:
        log.write(os.getcwd() + "\\n")
    sys.exit(0)
os.execv(os.environ["REAL_BUN"], ["bun", *sys.argv[1:]])
"""
LEGACY_NPM = """#!/bin/sh
[ "$*" = ci ] || exit 2
pwd >> "$FAKE_INSTALLS"
"""
LEGACY_DOCKER = """#!/bin/sh
case "$1" in
context) echo unix:///nonexistent/docker.sock ;;
version) echo 28.0.4 ;;
esac
"""


def published_source(root: Path, target: Path, environment: dict[str, str]) -> None:
    """Clone `root` into `target`, then commit there the tree that `git add -A` would publish.

    That tree is tracked files plus untracked files that are not ignored, with uncommitted
    changes and a pending merge's resolution, so a merge under verification rehearses its
    result rather than `HEAD`. Everything is written in the clone, with its own index: the
    repository at `root` keeps its index, refs, stash, working tree and merge state, and
    gains no objects. A tree that matches `HEAD` leaves the plain clone, as before.
    """
    env = {
        name: value
        for name, value in environment.items()
        if name not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY"}
    }

    def git(*argv: str, **options) -> bytes:
        return subprocess.run(
            ["git", *argv],
            env=options.pop("env", env),
            capture_output=True,
            timeout=300,
            check=True,
            **options,
        ).stdout

    git("clone", "--quiet", "--no-local", str(root), str(target))
    listed = git("-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    # Unmerged entries are listed once per stage; a deleted tracked file is not published.
    paths = sorted(
        {
            path.rstrip(b"/")
            for path in listed.split(b"\0")
            if path and os.path.lexists(root / os.fsdecode(path))
        }
    )
    private = target / ".git"
    index = {**env, "GIT_INDEX_FILE": str(private / "published-index")}
    # From the root: update-index reads the listed paths relative to the current directory.
    tree_of = ("-C", str(root), "--git-dir", str(private), "--work-tree", str(root))
    git(
        *tree_of,
        "update-index",
        "--add",
        "-z",
        "--stdin",
        input=b"\0".join(paths) + b"\0",
        env=index,
    )
    tree = git(*tree_of, "write-tree", env=index).decode().strip()
    (private / "published-index").unlink()
    if tree == git("-C", str(target), "rev-parse", "HEAD^{tree}").decode().strip():
        return
    identity = ("-c", "user.name=Rehearsal", "-c", "user.email=rehearsal@example.invalid")
    message = ("-m", "The working tree under verification")
    commit = git("-C", str(target), *identity, "commit-tree", tree, "-p", "HEAD", *message)
    git("-C", str(target), "reset", "--quiet", "--hard", commit.decode().strip())


class PublishedSourceTest(TemporaryCase):
    """The rehearsal's source is the tree under verification, built without touching it."""

    def setUp(self) -> None:
        super().setUp()
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            self.env.pop(name, None)
        self.real = self.tmp / "real"
        self.real.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.real / ".gitignore").write_text("ignored.txt\n")
        (self.real / "tracked.txt").write_text("committed\n")
        (self.real / "deleted.txt").write_text("deleted\n")
        self.git("add", ".gitignore", "tracked.txt", "deleted.txt")
        self.git("commit", "-q", "-m", "base")

    def git(self, *argv: str, check: bool = True) -> str:
        identity = ("-c", "user.name=T", "-c", "user.email=t@example.invalid")
        return subprocess.run(
            ["git", "--no-optional-locks", *identity, *argv],
            cwd=self.real,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
            check=check,
        ).stdout

    def state(self) -> tuple:
        git_dir = self.real / ".git"
        return (
            self.git("status", "--porcelain=v2", "--branch", "--untracked-files=all"),
            self.git("rev-parse", "HEAD"),
            (git_dir / "index").read_bytes(),
            self.git("for-each-ref"),
            self.git("stash", "list"),
            self.git("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False),
            sorted(
                path.relative_to(self.real)
                for path in self.real.rglob("*")
                if ".git" not in path.parts
            ),
        )

    def build(self) -> Path:
        before = self.state()
        source = self.tmp / f"source-{len(list(self.tmp.glob('source-*')))}"
        published_source(self.real, source, self.env)
        self.assertEqual(self.state(), before)
        status = subprocess.run(
            ["git", "-C", str(source), "status", "--porcelain"],
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(status.stdout, "")
        return source

    def tracked(self, source: Path) -> list[str]:
        listed = subprocess.run(
            ["git", "-C", str(source), "ls-files"],
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return listed.stdout.split()

    def test_a_clean_tree_gives_the_plain_clone(self) -> None:
        source = self.build()
        head = subprocess.run(
            ["git", "-C", str(source), "rev-parse", "HEAD"],
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(head.stdout, self.git("rev-parse", "HEAD"))

    def assert_dirty_tree_published(self, cwd: Path | None = None) -> None:
        (self.real / "tracked.txt").write_text("uncommitted\n")
        (self.real / "untracked.txt").write_text("untracked\n")
        (self.real / "ignored.txt").write_text("ignored\n")
        (self.real / "sub").mkdir()
        (self.real / "sub" / "nested.txt").write_text("nested\n")
        (self.real / "deleted.txt").unlink()
        with contextlib.chdir(cwd or Path.cwd()):
            source = self.build()
        self.assertEqual((source / "tracked.txt").read_text(), "uncommitted\n")
        self.assertEqual((source / "untracked.txt").read_text(), "untracked\n")
        self.assertEqual((source / "sub" / "nested.txt").read_text(), "nested\n")
        self.assertFalse((source / "ignored.txt").exists())
        self.assertFalse((source / "deleted.txt").exists())
        self.assertEqual(
            self.tracked(source), [".gitignore", "sub/nested.txt", "tracked.txt", "untracked.txt"]
        )

    def test_uncommitted_and_untracked_files_are_published_and_ignored_ones_are_not(self) -> None:
        self.assert_dirty_tree_published()

    def test_a_subdirectory_of_the_repository_as_current_directory_publishes_the_same(
        self,
    ) -> None:
        # The suite runs from its own folder, inside the repository it rehearses.
        self.assert_dirty_tree_published(cwd=self.real / "sub")

    def test_a_pending_merge_publishes_its_resolution(self) -> None:
        self.git("switch", "-q", "-c", "side")
        (self.real / "tracked.txt").write_text("side\n")
        self.git("commit", "-q", "-am", "side")
        self.git("switch", "-q", "main")
        (self.real / "tracked.txt").write_text("main\n")
        self.git("commit", "-q", "-am", "main")
        # With the identity, as git refuses a merge without one where it cannot guess an email (CI).
        merge = subprocess.run(
            ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid"]
            + ["merge", "--no-ff", "--no-commit", "side"],
            cwd=self.real,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(merge.returncode, 0)
        self.assertIn("CONFLICT", merge.stdout)
        self.assertTrue(self.git("rev-parse", "-q", "--verify", "MERGE_HEAD").strip())
        (self.real / "tracked.txt").write_text("resolved\n")
        self.git("add", "tracked.txt")
        source = self.build()
        self.assertEqual((source / "tracked.txt").read_text(), "resolved\n")
        self.assertTrue(self.git("rev-parse", "-q", "--verify", "MERGE_HEAD").strip())


class LegacyTest(TemporaryCase):
    """The cut ledger's holds and the transition rehearsal, without Docker."""

    def ledger(self) -> tuple[Path, dict]:
        checkout = self.tmp / "checkout"
        for name, text in ((legacy.ARCHIVE, legacy.ARCHIVED), (legacy.CITED, legacy.EVIDENCE)):
            (checkout / name).parent.mkdir(parents=True, exist_ok=True)
            (checkout / name).write_text(text, encoding="utf-8")
        return checkout, legacy.synthetic_ledger(checkout, "0" * 40)

    def check(self, ledger: dict, checkout: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(STARTERS / "fixtures" / "legacy.py"),
                "check",
                "--ledger",
                self.file("ledger.json", ledger),
                "--checkout",
                str(checkout),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_a_complete_ledger_passes(self) -> None:
        checkout, ledger = self.ledger()
        result = self.check(ledger, checkout)
        self.assertEqual((result.returncode, result.stdout), (0, "PASS\n"), result.stderr)

    def test_an_unresolved_row_holds_the_cut_and_names_it(self) -> None:
        checkout, ledger = self.ledger()
        for field in ("disposition", "decision", "evidence", "revision", "entryPoints"):
            with self.subTest(field):
                broken = copy.deepcopy(ledger)
                del broken["records"][0][field]
                result = self.check(broken, checkout)
                self.assertEqual(result.returncode, 1)
                self.assertIn("HOLD record plan rehearsal-inflight", result.stdout)
        del ledger["records"][-1]
        self.assertIn("HOLD record sibling datasets: not listed", legacy.holds(ledger, checkout))

    def test_a_broken_protected_citation_holds_the_cut_and_names_it(self) -> None:
        checkout, ledger = self.ledger()
        cited = checkout / legacy.CITED
        cited.write_text("# Renamed\n", encoding="utf-8")
        self.assertRegex("\n".join(legacy.holds(ledger, checkout)), "missing anchor")
        cited.unlink()
        result = self.check(ledger, checkout)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"HOLD protected {legacy.ARCHIVE}: broken link", result.stdout)
        with (checkout / legacy.ARCHIVE).open("a", encoding="utf-8") as archive:
            archive.write("edited\n")
        self.assertRegex("\n".join(legacy.holds(ledger, checkout)), "bytes differ")

    def test_usage_errors_exit_2(self) -> None:
        for argv in ([], ["rehearse"], ["check", "--ledger", "x"]):
            with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    legacy.main(argv)
                self.assertEqual(raised.exception.code, 2)

    @unittest.skipIf((ROOT / legacy.PLAN).exists(), "a rehearsal's private lane cannot nest one")
    def test_the_rehearsal_runs_and_leaves_its_source_alone(self) -> None:
        fake = self.tmp / "bin"
        fake.mkdir()
        scripts = {"npx": LEGACY_NPX, "bun": LEGACY_BUN, "docker": LEGACY_DOCKER}
        scripts |= {"npm": LEGACY_NPM}
        scripts |= {"dprint": "#!/bin/sh\n", "ruff": "#!/bin/sh\n"}
        for name, text in scripts.items():
            (fake / name).write_text(text, encoding="utf-8")
            (fake / name).chmod(0o755)
        home = self.tmp / "container-home"
        home.mkdir()
        environment = {
            **os.environ,
            "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}",
            "REAL_BUN": shutil.which("bun"),
            "FAKE_HOME": str(home),
            "FAKE_STATE": str(self.tmp / "state.json"),
            "FAKE_VERIFIES": str(self.tmp / "verifies.txt"),
            "FAKE_INSTALLS": str(self.tmp / "installs.txt"),
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        # A private original: other sessions may move this repository's refs meanwhile. It
        # holds the tree under verification, such as a merge resolved but not yet committed.
        source = self.tmp / "original"
        published_source(ROOT, source, environment)
        work = self.tmp / "rehearsal"
        argv = [sys.executable, "-B", str(STARTERS / "fixtures" / "legacy.py"), "rehearse"]
        result = subprocess.run(
            [*argv, "--source", str(source), "--work", str(work)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        block = (work / "evidence.txt").read_text(encoding="utf-8")
        self.assertIn("result=PASS", block)
        self.assertNotIn("=FAIL", block)
        self.assertEqual(block.count("\ncheck."), 12, block)
        # The private lane's primary checkout gets the host install before it verifies.
        installed = (self.tmp / "installs.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual([Path(line).name for line in installed], ["private"])
        # Both lanes verify, before and after the revert.
        verified = (self.tmp / "verifies.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            [Path(line).name for line in verified],
            ["private-linked", "public", "public", "private-linked"],
        )
        again = subprocess.run(
            [*argv, "--source", str(source), "--work", str(work)],
            env=environment,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(again.returncode, 2)
        # The contributor lane verifies its own clone, which by then holds the contributor's
        # work: a rehearsal nested there takes that clone as its source.
        nested = subprocess.run(
            [*argv, "--source", str(work / "public"), "--work", str(self.tmp / "nested")],
            env=environment,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        self.assertEqual(nested.returncode, 0, nested.stdout + nested.stderr)


class ContainerHomeTest(unittest.TestCase):
    def test_no_published_file_names_the_container_home(self) -> None:
        """Inside the container it is the running user's home, so the release scan would fail."""
        with mock.patch.object(sys, "path", [str(ROOT / "templates/public-release"), *sys.path]):
            import scan_root
        found = [
            str(finding)
            for finding in scan_root.scan_root(ROOT, [CONTAINER_HOME])
            if finding.scan == "private-path" and not finding.path.startswith("node_modules/")
        ]
        self.assertEqual(found, [])


class WorkflowTest(unittest.TestCase):
    RUNNERS = {
        "devcontainer-amd64": "ubuntu-24.04",
        "devcontainer-arm64": "ubuntu-24.04-arm",
        "devcontainer-adoption": "ubuntu-24.04",
        "devcontainer-desktop": "ubuntu-24.04",
        "devcontainer-unattended": "ubuntu-24.04",
    }

    @classmethod
    def setUpClass(cls) -> None:
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        head, jobs = cls.text.split("\njobs:\n")
        cls.head = head
        parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", jobs, flags=re.M)
        cls.jobs = dict(zip(parts[1::2], parts[2::2]))

    @staticmethod
    def run_scripts(job: str) -> list[str]:
        blocks = re.findall(r"^( +)run: \|\n((?:(?:\1 .*)?\n)+)", job, re.M)
        return [body for _, body in blocks] + re.findall(r"^ +run: (?!\|)(.+)$", job, re.M)

    def test_trigger_permissions_and_concurrency(self) -> None:
        self.assertIn("\non:\n  pull_request:\n\npermissions: {}\n", self.head)
        self.assertIn(
            "group: devcontainer-${{ github.event.pull_request.number }}\n"
            "  cancel-in-progress: true",
            self.head,
        )

    def test_jobs(self) -> None:
        self.assertLessEqual({"devcontainer-amd64", "devcontainer-arm64"}, set(self.jobs))
        for name, job in self.jobs.items():
            with self.subTest(name):
                self.assertIn(f"\n    runs-on: {self.RUNNERS[name]}\n", f"\n{job}")
                self.assertRegex(job, r"(?m)^    timeout-minutes: \d+$")
                self.assertRegex(job, r"(?m)^    permissions:\n      contents: read\n    \S")
                self.assertIn("ref: ${{ github.event.pull_request.head.sha }}", job)
                self.assertIn("persist-credentials: false", job)
                for use in re.findall(r"uses:\s*(\S+)", job):
                    self.assertRegex(use, r"@[0-9a-f]{40}$")
                for script in self.run_scripts(job):
                    self.assertNotIn("${{", script)

    def test_architecture_jobs_report_the_locked_checks(self) -> None:
        checks = (
            "locked_build",
            "lock_match",
            "tool_versions",
            "bad_checksum_refused",
            "clean_clone_up",
            "verify_in_container",
            "setup_idempotent",
            "hooks_path_preserved",
            "failed_install_safe",
            "partial_staging",
            "hook_formats",
            "inspection",
            "base_uploaded",
        )
        for name in ("devcontainer-amd64", "devcontainer-arm64"):
            for check in checks:
                with self.subTest(job=name, check=check):
                    self.assertIn(f"\n        id: {check}\n", self.jobs[name])
                    self.assertIn(f"${{{{ steps.{check}.outcome }}}}", self.jobs[name])
                    self.assertIn(f'echo "check.{check}=', self.jobs[name])

    def test_adoption_job(self) -> None:
        for arch in ("amd64", "arm64"):
            job = self.jobs[f"devcontainer-{arch}"]
            with self.subTest(arch):
                self.assertRegex(job, r"actions/upload-artifact@[0-9a-f]{40} # v")
                self.assertIn(f"name: base-image-{arch}\n", job)
                self.assertIn("retention-days: 1\n", job)
        job = self.jobs["devcontainer-adoption"]
        self.assertIn("needs: [devcontainer-amd64, devcontainer-arm64]\n", job)
        self.assertEqual(len(re.findall(r"actions/download-artifact@[0-9a-f]{40} # v", job)), 2)
        self.assertIn("-p 127.0.0.1:5000:5000", job)
        for check in (
            "arch_guard",
            "index_platforms",
            "spoke_by_digest",
            "thin_child",
            "missing_digest_fails",
            "floating_ref_refused",
            "pin_revert",
            "governance_registry_stopped",
        ):
            with self.subTest(check):
                self.assertIn(f"\n        id: {check}\n", job)
                self.assertIn(f"${{{{ steps.{check}.outcome }}}}", job)
                self.assertIn(f'echo "check.{check}=', job)

    def test_desktop_job(self) -> None:
        job = self.jobs["devcontainer-desktop"]
        for check in (
            "arch_guard",
            "base_build",
            "contributor_default",
            "desktop_up",
            "loopback_only",
            "daemon_settings",
            "fingerprint_match",
            "verify_over_ssh",
            "path_and_user",
            "session_unprivileged",
            "sftp",
            "separate_network_blocked",
            "refusals",
            "distinct_host_keys",
            "restart_and_recreate",
            "account_state",
            "wrong_uid_refused",
            "changed_identity_refused",
            "clone_unchanged",
        ):
            with self.subTest(check):
                self.assertIn(f"\n        id: {check}\n", job)
                self.assertIn(f"${{{{ steps.{check}.outcome }}}}", job)
                self.assertIn(f'echo "check.{check}=', job)

    def test_unattended_job(self) -> None:
        job = self.jobs["devcontainer-unattended"]
        for check in (
            "arch_guard",
            "base_build",
            "verify_egress",
            "command_run",
            "wrong_commit_refused",
            "guard_unavailable_refused",
            "proxy_unavailable_refused",
            "host_blocked",
            "isolation_inspect",
            "rule_dump",
            "proxy_loss",
            "dns_answers_refused",
            "secret_private",
            "export_refused_with_secret",
            "patch_export",
            "cleanup_scoped",
        ):
            with self.subTest(check):
                self.assertIn(f"\n        id: {check}\n", job)
                self.assertIn(f"${{{{ steps.{check}.outcome }}}}", job)
                self.assertIn(f'echo "check.{check}=', job)

    def test_forbidden_constructs(self) -> None:
        code = "\n".join(line.split("#")[0] for line in self.text.splitlines())
        for word in ("image:", "secrets.", "pull_request_target", "setup-qemu-action", "binfmt"):
            with self.subTest(word):
                self.assertNotRegex(code, rf"(?m)(?<![\w-]){re.escape(word)}")

    def test_run_steps_start_only_digest_pinned_or_locally_built_images(self) -> None:
        with_value = {"--user", "--pull", "--platform", "--name", "--network", "--entrypoint"}
        with_value |= {"-p", "-v", "-e", "-w", "-u", "--mount", "--env", "--publish", "--volume"}
        for name, job in self.jobs.items():
            script = "\n".join(self.run_scripts(job)).replace("\\\n", " ")
            built = set(re.findall(r" -t (\S+)", script))
            for command in re.findall(r"docker (?:run|create|pull) ([^\n]*)", script):
                words = iter(shlex.split(command.split("'")[0]))
                for word in words:
                    if word in with_value:
                        next(words)
                    elif not word.startswith("-"):
                        with self.subTest(job=name, image=word):
                            self.assertTrue(word in built or "@sha256:" in word)
                        break

    def test_committed_workflow_passes_the_pins_check(self) -> None:
        sys.path.insert(0, str(ROOT / "templates" / "github"))
        self.addCleanup(sys.path.remove, str(ROOT / "templates" / "github"))
        from fixture_repo import Repo, run_script

        repo = Repo()
        self.addCleanup(repo.cleanup)
        base = repo.commit({"README.md": "base\n"}, "base")
        head = repo.commit({".github/workflows/devcontainer.yml": self.text}, "workflow")
        result = run_script("static_check.py", repo, "pins", "--base", base, "--head", head)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("1 changed workflow file(s)", result.stdout)


if __name__ == "__main__":
    unittest.main()
