import contextlib
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import install_workflow  # noqa: E402

HERE = Path(__file__).resolve().parent
INSTALLER = HERE / "install_workflow.py"
BUILD = HERE / "build_bundle.py"
ADOPTION = HERE.parents[1] / "docs" / "consumer-adoption.md"
ENVIRONMENT = {
    **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "PYTHONDONTWRITEBYTECODE": "1",
}
VARIABLES = (
    "HOME",
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "ENABLE_CLAUDEAI_MCP_SERVERS",
    "CLAUDE_CODE_DISABLE_ARTIFACT",
    "MARKER",
)
# A fake client. It answers `features list` as Codex 0.180.0 does (FAKE_FEATURES replaces the
# answer, FAKE_FEATURES_EXIT its exit status, FAKE_FEATURES_SLEEP delays it and FAKE_FEATURES_LOG
# records each call), and otherwise reports the variables it started with.
FAKE_CLIENT = f"""#!{sys.executable}
import json, os, sys, time
if sys.argv[1:] == ["features", "list"]:
    log = os.environ.get("FAKE_FEATURES_LOG")
    if log:
        with open(log, "a") as stream:
            stream.write(json.dumps([os.getcwd(), os.environ.get("CODEX_HOME")]) + "\\n")
    time.sleep(float(os.environ.get("FAKE_FEATURES_SLEEP", "0")))
    default = "apps stable false\\nplugins stable false\\nremote_plugin stable false"
    print(os.environ.get("FAKE_FEATURES", default))
    sys.exit(int(os.environ.get("FAKE_FEATURES_EXIT", "0")))
print("STARTED", json.dumps([os.environ.get(k) for k in {VARIABLES!r}]))
"""
_CLIENT_DIRECTORY = tempfile.TemporaryDirectory()
CLIENT_SCRIPT = Path(_CLIENT_DIRECTORY.name) / "client"
CLIENT_SCRIPT.write_text(FAKE_CLIENT, encoding="utf-8")
CLIENT_SCRIPT.chmod(0o755)
CLIENT = [str(CLIENT_SCRIPT)]
# The user-level and system-level paths a client may read outside the profile.
OUTSIDE_PROFILE = (
    ".claude.json",
    "rules/",
    "~/.claude/skills",
    "~/.claude/agents",
    "~/.claude/commands",
    "~/.agents/skills",
    "/Library/Application Support/ClaudeCode/",
    "managed-mcp.json",
    "~/.config/anthropic",
    "~/.claude/child-logs/",
    "CLAUDE.md",
    "CLAUDE.local.md",
    "config.toml",
    "auth.json",
    "AGENTS.md",
    "AGENTS.override.md",
    "$HOME/.agents/skills",
    "/etc/codex/requirements.toml",
    "/etc/codex/managed_config.toml",
    "/etc/codex/skills",
    "com.openai.codex",
    "skills/synced/",
    "plugins/synced/",
    "plugins/cache/",
)
COSIGN = b"#!/bin/sh\nexit 1\n"
RELEASES = "https://github.com/samata-ml/workflow/releases/download/"
LOCK = "scripts/dev/workflow.lock.json"
COPY = "scripts/dev/install-workflow.py"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, env=ENVIRONMENT, capture_output=True, text=True
    )
    if result.returncode:
        raise AssertionError(f"git {args}: {result.stderr}")
    return result.stdout.strip()


def init(root: Path) -> None:
    root.mkdir(parents=True)
    git(root, "init", "--quiet", "--initial-branch=main", "--template=")
    git(root, "config", "user.name", "Fixture")
    git(root, "config", "user.email", "fixture@example.invalid")


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def save(root: Path, *paths: str) -> str:
    git(root, "add", "--force" if paths else "--all", *paths)
    git(root, "commit", "--quiet", "--allow-empty", "-m", "Fixture")
    return git(root, "rev-parse", "HEAD")


class Release:
    """A bundle built by build_bundle.py from a source commit, with its lock."""

    def __init__(self, base: Path, source: Path, skills: list[str]):
        self.commit = save(source)
        self.bundle = base / f"{self.commit}.tar.gz"
        command = [sys.executable, str(BUILD), "--source", self.commit, "--bundle"]
        command += [str(self.bundle), "--release-manifest", str(base / f"{self.commit}.json")]
        subprocess.run(command, cwd=source, env=ENVIRONMENT, check=True, capture_output=True)
        self.data = self.bundle.read_bytes()
        self.skills = skills

    def lock(self, data: bytes | None = None, **changes) -> dict:
        url = f"{RELEASES}workflow-bundle-{self.commit[:12]}/workflow-bundle.tar.gz"
        pin = {"url": "https://example.invalid/cosign", "sha256": sha256(COSIGN)}
        return {
            "version": 1,
            "repository": "samata-ml/workflow",
            "commit": self.commit,
            "bundle": {
                "url": url,
                "sha256": sha256(data or self.data),
                "attestationUrl": f"{url}.sigstore.json",
            },
            "signer": dict(install_workflow.SIGNER),
            "verifier": {
                "tool": "cosign",
                "version": "3.1.7",
                "platforms": {key: dict(pin) for key in install_workflow.PLATFORMS},
            },
            "skills": self.skills,
        } | changes


class Releases(unittest.TestCase):
    """Two releases of one source repository, shared by every test."""

    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        source = base / "source"
        init(source)
        for name in ("alpha", "beta"):
            write(source, f"global-skills/{name}/SKILL.md", f"# {name}\n")
        write(source, "subagents/codebase-scout.md", "# Scout\n")
        write(source, install_workflow.INSTALLER, INSTALLER.read_text(encoding="utf-8"))
        cls.first = Release(base, source, ["alpha", "beta"])
        write(source, "global-skills/alpha/SKILL.md", "# alpha, second release\n")
        cls.second = Release(base, source, ["alpha"])


class AdopterCase(Releases):
    """An adopter clone whose trusted `main` tracks the lock and the installer copy."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        patched = mock.patch.dict(os.environ, {**ENVIRONMENT, "HOME": str(self.home)}, clear=True)
        patched.start()
        self.addCleanup(patched.stop)
        self.repo = self.base / "adopter"
        self.workflow = self.repo / ".workflow"
        self.launcher = self.workflow / "bin" / "install_workflow.py"
        self.profile = self.workflow / "profile"
        self.downloads: list[str] = []
        self.environments: list[dict] = []
        self.indexes: dict[str, bytes] = {}
        self.signatures: dict[str, str] = {}
        self.verified: list[tuple[str, dict]] = []
        self.attested: dict[str, str] = {}
        self.assets: dict[str, bytes] = {"https://example.invalid/cosign": COSIGN}
        init(self.repo)
        write(
            self.repo,
            ".gitignore",
            ".workflow/\n.worktrees/\n.claude/worktrees/\n.claude/settings.local.json\n"
            "node_modules/\n",
        )
        write(self.repo, "AGENTS.md", "# Agents\n")
        (self.repo / "CLAUDE.md").symlink_to("AGENTS.md")
        write(self.repo, ".claude/settings.json", "{}\n")
        write(self.repo, ".githooks/pre-commit", "#!/bin/sh\n")
        write(self.repo, ".github/workflows/x.yml", "on: push\n")
        write(self.repo, "src/a.py", "a = 1\n")
        write(self.repo, "docs/notes.md", "# Notes\n")
        write(self.repo, COPY, INSTALLER.read_text(encoding="utf-8"))
        self.publish(self.first)
        self.publish(self.second)
        self.set_lock(self.first.lock())
        self.main = save(self.repo)

    # Fixture release host and verifier

    def publish(self, release: Release, data: bytes | None = None, identity=None) -> None:
        data = data or release.data
        url = release.lock()["bundle"]["url"]
        self.assets[url] = data
        self.assets[f"{url}.sigstore.json"] = json.dumps(
            {
                "identity": identity or install_workflow.SIGNER["identity"],
                "sha256": sha256(data),
            }
        ).encode()

    def fetch(self, url: str, destination: Path) -> None:
        self.downloads.append(url)
        destination.write_bytes(self.assets[url])

    def verifier(self, cosign, bundle, attestation, signer, environment) -> None:
        self.environments.append(environment)
        claim = json.loads(attestation.read_bytes())
        if claim != {"identity": signer["identity"], "sha256": sha256(bundle.read_bytes())}:
            raise install_workflow.Refused("attestation verification failed")

    def publish_image(
        self, name: str, platforms=("amd64", "arm64"), identity: str | None = None
    ) -> dict:
        """Serve an image index, sign it and return its lock entry."""
        entries = [
            {"digest": f"sha256:{sha256((name + arch).encode())}", "platform": platform}
            for arch in platforms
            for platform in [{"os": "linux", "architecture": arch}]
        ]
        data = json.dumps(
            {"mediaType": "application/vnd.oci.image.index.v1+json", "manifests": entries}
        ).encode()
        image = {"reference": "ghcr.io/samata-ml/x", "digest": f"sha256:{sha256(data)}"}
        self.indexes[image["digest"]] = data
        self.signatures[f"{image['reference']}@{image['digest']}"] = (
            identity or install_workflow.SIGNER["identity"]
        )
        return image

    def registry(self, reference: str, digest: str) -> bytes:
        return self.indexes[digest]

    def image_verifier(self, cosign, image, signer, environment) -> None:
        self.verified.append((image, environment))
        if self.signatures.get(image) != signer["identity"]:
            raise install_workflow.Refused("image signature verification failed")

    def set_lock(self, lock: dict, root: Path | None = None) -> None:
        write(root or self.repo, LOCK, json.dumps(lock, indent=2) + "\n")

    # Running

    def run_main(self, *argv: str, cwd: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        previous = os.getcwd()
        os.chdir(cwd or self.repo)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = install_workflow.main(
                        list(argv),
                        fetch=self.fetch,
                        verifier=self.verifier,
                        registry=self.registry,
                        image_verifier=self.image_verifier,
                    )
                except SystemExit as error:
                    code = error.code
        finally:
            os.chdir(previous)
        return code, out.getvalue(), err.getvalue()

    def install(self, cwd: Path | None = None) -> None:
        code, _, err = self.run_main("install", cwd=cwd)
        self.assertEqual(code, 0, err)

    def session(self, cwd: Path, *options: str, script: Path | None = None, name="claude-code"):
        command = [sys.executable, str(script or self.launcher), "session", *options]
        command += ["--client", name] if name else []
        command += ["--", *CLIENT]
        return subprocess.run(
            command, cwd=cwd, env=dict(os.environ), capture_output=True, text=True
        )

    def reviewer(self, cwd: Path, reviewed: str = "HEAD", **kwargs):
        return self.session(cwd, "--role", "reviewer", "--reviewed-ref", reviewed, **kwargs)

    def assertStarts(self, result, name: str = "claude-code") -> None:
        """The client started with the environment of its `--client` value."""
        self.assertEqual(result.returncode, 0, result.stderr)
        started, _, values = result.stdout.strip().partition(" ")
        self.assertEqual(started, "STARTED")
        home = str(self.home) if name == "claude-code" else str(self.profile)
        self.assertEqual(
            json.loads(values),
            [
                home,
                f"{self.profile}/.claude",
                f"{self.profile}/.codex",
                "false",
                "1",
                os.environ.get("MARKER"),
            ],
        )

    def assertRefuses(self, result, *fragments: str, code: int = 1) -> None:
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn("STARTED", result.stdout)
        for fragment in fragments:
            self.assertIn(fragment, result.stderr)

    def worktree(self, name: str = "review", ref: str = "main") -> Path:
        """Return a fresh linked worktree on branch `name` at `ref`, inside the primary."""
        path = self.repo / ".worktrees" / name
        if path.exists():
            shutil.rmtree(path)
            git(self.repo, "worktree", "prune")
        git(self.repo, "worktree", "add", "--quiet", "-B", name, str(path), ref)
        return path

    def snapshot(self, root: Path | None = None) -> dict[str, str]:
        """Return every entry under `.workflow/` outside the tool cache."""
        root = root or self.workflow
        entries = {}
        for path in sorted(root.rglob("*")):
            name = path.relative_to(root).as_posix()
            if name.split("/")[0] == "tools":
                continue
            if path.is_symlink():
                entries[name] = f"-> {os.readlink(path)}"
            elif path.is_file():
                entries[name] = f"{path.stat().st_mode & 0o777:o} {sha256(path.read_bytes())}"
        return entries

    def clone_state(self) -> tuple[str, str, bytes]:
        return (
            git(self.repo, "rev-parse", "HEAD"),
            git(self.repo, "status", "--porcelain", "--untracked-files=all"),
            (self.repo / ".git/index").read_bytes(),
        )


class InstallTests(AdopterCase):
    def test_install_writes_exactly_the_profile_layout_without_credentials_or_home(self):
        os.environ["GITHUB_TOKEN"] = "fixture-token"
        os.environ["SIGSTORE_ROOT_FILE"] = "/nonexistent"
        self.install()
        bundle = self.workflow / "bundle" / self.first.commit
        shared = self.profile / ".agents" / "skills"
        own = self.profile / ".claude" / "skills"
        self.assertTrue(own.is_dir() and not own.is_symlink())
        links = {
            path.relative_to(self.profile).as_posix(): Path(os.readlink(path))
            for path in self.profile.rglob("*")
            if path.is_symlink()
        }
        self.assertEqual(
            links,
            {
                ".agents/skills/alpha": bundle / "global-skills/alpha",
                ".agents/skills/beta": bundle / "global-skills/beta",
                ".claude/skills/alpha": bundle / "global-skills/alpha",
                ".claude/skills/beta": bundle / "global-skills/beta",
                ".gemini/config/skills": shared,
                ".claude/agents/codebase-scout.md": bundle / "subagents/codebase-scout.md",
            },
        )
        files = sorted(p for p in self.profile.rglob("*") if p.is_file() and not p.is_symlink())
        settings, config = (
            self.profile / ".claude/settings.json",
            self.profile / ".codex/config.toml",
        )
        self.assertEqual(files, [settings, config])
        self.assertEqual(
            json.loads(settings.read_bytes()),
            {
                "disableClaudeAiConnectors": True,
                "enableArtifact": False,
                "syncClaudeAiPlugins": False,
                "syncClaudeAiSkills": False,
            },
        )
        self.assertEqual(
            config.read_text(encoding="utf-8"),
            "[features]\napps = false\nplugins = false\nremote_plugin = false\n",
        )
        for name in (".claude", ".codex"):
            directory = self.profile / name
            self.assertTrue(directory.is_dir() and not directory.is_symlink(), name)
        self.assertTrue(all(target.is_relative_to(self.repo) for target in links.values()))
        [environment] = self.environments
        tools = self.workflow / "tools"
        self.assertEqual(environment["HOME"], str(tools / "home"))
        self.assertEqual(environment["TUF_ROOT"], str(tools / "sigstore"))
        self.assertNotIn("GITHUB_TOKEN", environment)
        self.assertNotIn("SIGSTORE_ROOT_FILE", environment)
        self.assertEqual(list(self.home.iterdir()), [])

        content = (bundle / install_workflow.INSTALLER).read_bytes()
        self.assertEqual(content, INSTALLER.read_bytes())
        self.assertEqual(self.launcher.read_bytes(), content)
        self.assertEqual(self.launcher.stat().st_mode & 0o777, 0o755)
        state = json.loads((self.workflow / "state.json").read_bytes())
        self.assertEqual(
            state,
            {
                "version": 1,
                "commit": self.first.commit,
                "lockSha256": sha256((self.repo / LOCK).read_bytes()),
                "launcherSha256": sha256(content),
            },
        )

    def test_verify_prints_one_result_and_installs_nothing(self):
        code, out, err = self.run_main("verify")
        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(out),
            {"ok": True, "commit": self.first.commit, "skills": ["alpha", "beta"]},
        )
        self.assertFalse(self.profile.exists())
        self.assertFalse((self.workflow / "state.json").exists())

        self.publish(self.first, identity="someone else")
        code, out, _ = self.run_main("verify")
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_bad_locks_stop_before_any_download(self):
        lock = self.first.lock()
        without_signer = {key: value for key, value in lock.items() if key != "signer"}
        other = "https://example.invalid/other"
        cases = {
            "identity": self.first.lock(signer=lock["signer"] | {"identity": other}),
            "issuer": self.first.lock(signer=lock["signer"] | {"issuer": other}),
            "no signer": without_signer,
            "unknown key": self.first.lock(extra=1),
            "url": self.first.lock(bundle=lock["bundle"] | {"url": other}),
            "no skills": self.first.lock(skills=[]),
            "unsorted skills": self.first.lock(skills=["beta", "alpha"]),
            "duplicate skills": self.first.lock(skills=["alpha", "alpha"]),
            "skill name": self.first.lock(skills=["../alpha"]),
            "tagged image": self.first.lock(
                image={"reference": "ghcr.io/samata-ml/x:latest", "digest": f"sha256:{'0' * 64}"}
            ),
        }
        for label, bad in cases.items():
            with self.subTest(label):
                self.set_lock(bad)
                code, _, err = self.run_main("install")
                self.assertEqual(code, 2, err)
                self.assertEqual(self.downloads, [])
                self.assertFalse(self.profile.exists())

    def rebuilt(self, extra=(), change=None) -> bytes:
        """Return the second bundle with added tar entries or altered members."""
        output = io.BytesIO()
        with tarfile.open(fileobj=io.BytesIO(self.second.data), mode="r:gz") as source:
            with gzip.GzipFile(mode="wb", fileobj=output, mtime=0) as compressed:
                with tarfile.open(fileobj=compressed, mode="w") as archive:
                    for member in source:
                        content = source.extractfile(member).read() if member.isfile() else None
                        if change and member.name == "global-skills/alpha/SKILL.md":
                            content = change(member, content)
                        archive.addfile(member, content and io.BytesIO(content))
                    for name, kind in extra:
                        info = tarfile.TarInfo(name)
                        info.type = kind
                        info.linkname = "SKILL.md" if kind == tarfile.SYMTYPE else ""
                        archive.addfile(info, io.BytesIO(b""))
        return output.getvalue()

    def test_failed_verification_leaves_the_previous_install_unchanged(self):
        self.install()
        before = self.snapshot()

        def other_content(member, content):
            member.size = 1
            return b"x"

        def other_mode(member, content):
            member.mode = 0o755
            return content

        archives = {
            "dot dot": self.rebuilt([("../evil", tarfile.REGTYPE)]),
            "absolute": self.rebuilt([("/tmp/evil", tarfile.REGTYPE)]),
            "symlink": self.rebuilt([("global-skills/alpha/link", tarfile.SYMTYPE)]),
            "unlisted": self.rebuilt([("global-skills/alpha/extra", tarfile.REGTYPE)]),
            "duplicate": self.rebuilt([("subagents/codebase-scout.md", tarfile.REGTYPE)]),
            "digest": self.rebuilt(change=other_content),
            "mode": self.rebuilt(change=other_mode),
        }
        for label, data in archives.items():
            with self.subTest(label):
                self.publish(self.second, data)
                self.set_lock(self.second.lock(data))
                code, _, err = self.run_main("install")
                self.assertEqual(code, 1, err)
                self.assertEqual(self.snapshot(), before)

        self.publish(self.second)
        cases = {
            "checksum": (self.second.lock(b"other"), None, "checksum does not match"),
            "attestation": (self.second.lock(), b"{}", "attestation verification failed"),
            "identity": (self.second.lock(), "identity", "attestation verification failed"),
            "missing skill": (self.second.lock(skills=["alpha", "gamma"]), None, "lacks"),
        }
        for label, (lock, attestation, message) in cases.items():
            with self.subTest(label):
                self.publish(
                    self.second, identity="intruder" if attestation == "identity" else None
                )
                if attestation == b"{}":
                    self.assets[f"{lock['bundle']['url']}.sigstore.json"] = attestation
                self.set_lock(lock)
                code, _, err = self.run_main("install")
                self.assertEqual(code, 1, err)
                self.assertIn(message, err)
                self.assertEqual(self.snapshot(), before)

    def test_cosign_with_another_digest_is_refused(self):
        self.assets["https://example.invalid/cosign"] = b"other"
        code, _, err = self.run_main("install")
        self.assertEqual(code, 1)
        self.assertIn("cosign checksum mismatch", err)
        self.assertEqual(self.environments, [])

    def test_repeat_switch_and_rollback_preserve_the_clone_and_the_profile(self):
        self.install()
        write(self.profile, ".claude/history.jsonl", "sign-in state\n")
        write(self.profile, ".codex/auth.json", "sign-in state\n")
        (self.profile / ".agents/skills/domain").symlink_to(self.repo / "docs")
        first = self.snapshot()
        self.install()
        self.assertEqual(self.snapshot(), first)
        # An existing settings file is the client's and the operator's to change.
        settings = self.profile / ".claude/settings.json"
        settings.write_text('{"theme": "dark"}', encoding="utf-8")
        config = self.profile / ".codex/config.toml"
        config.write_text("[tui]\nscreen_reader_detection_done = true\n", encoding="utf-8")
        self.install()
        self.assertEqual(settings.read_text(encoding="utf-8"), '{"theme": "dark"}')
        self.assertEqual(
            config.read_text(encoding="utf-8"), "[tui]\nscreen_reader_detection_done = true\n"
        )
        first = self.snapshot()

        self.set_lock(self.second.lock())
        save(self.repo)
        state = self.clone_state()
        self.install()
        self.assertEqual(self.clone_state(), state)
        second = self.snapshot()
        self.assertNotIn("profile/.agents/skills/beta", second)
        self.assertNotIn("profile/.claude/skills/beta", second)
        self.assertIn(self.second.commit, second["profile/.claude/skills/alpha"])
        self.assertIn("profile/.agents/skills/domain", second)
        self.assertIn(self.second.commit, second["profile/.agents/skills/alpha"])

        git(self.repo, "revert", "--no-edit", "HEAD")
        state = self.clone_state()
        self.install()
        self.assertEqual(self.clone_state(), state)
        restored = self.snapshot()
        for name in first:
            if not name.startswith(f"bundle/{self.second.commit}"):
                self.assertEqual(restored[name], first[name], name)
        for name in (".claude/history.jsonl", ".codex/auth.json"):
            self.assertEqual(
                (self.profile / name).read_text(encoding="utf-8"), "sign-in state\n", name
            )

    def test_a_file_in_place_of_a_managed_link_is_not_overwritten(self):
        write(self.profile, ".claude/agents/codebase-scout.md", "mine\n")
        code, _, err = self.run_main("install")
        self.assertEqual(code, 1)
        self.assertIn("are not links", err)
        self.assertFalse((self.workflow / "bundle").exists())

    def test_an_earlier_shared_claude_skills_link_becomes_a_directory(self):
        self.install()
        own = self.profile / ".claude/skills"
        shutil.rmtree(own)
        own.symlink_to(self.profile / ".agents/skills")
        self.install()
        self.assertTrue(own.is_dir() and not own.is_symlink())
        self.assertEqual(sorted(path.name for path in own.iterdir()), ["alpha", "beta"])
        for name in ("alpha", "beta"):
            self.assertTrue((self.profile / ".agents/skills" / name).is_symlink(), name)

    def test_a_claude_skill_directory_that_install_did_not_make_is_refused(self):
        other = self.workflow / "other"
        other.mkdir(parents=True)
        path = self.profile / ".claude/skills"
        path.parent.mkdir(parents=True)
        for label, make in (
            ("file", lambda: path.write_text("mine\n", encoding="utf-8")),
            ("link", lambda: path.symlink_to(other)),
        ):
            with self.subTest(label):
                make()
                code, _, err = self.run_main("install")
                self.assertEqual(code, 1, err)
                self.assertIn(str(path), err)
                self.assertFalse((self.workflow / "bundle").exists())
                self.assertEqual(list(other.iterdir()), [])
                path.unlink()

    def test_a_client_directory_that_is_not_a_real_directory_is_refused(self):
        other = self.workflow / "other"
        other.mkdir(parents=True)
        path = self.profile / ".codex"
        path.parent.mkdir()
        for label, make in (
            ("file", lambda: path.write_text("mine\n", encoding="utf-8")),
            ("symlink", lambda: path.symlink_to(other)),
        ):
            with self.subTest(label):
                make()
                code, _, err = self.run_main("install")
                self.assertEqual(code, 1, err)
                self.assertIn("are not real directories", err)
                self.assertFalse((self.workflow / "bundle").exists())
                self.assertFalse((self.workflow / "state.json").exists())
                path.unlink()

    def test_each_client_gets_its_environment_whatever_it_inherits(self):
        self.install()
        linked = self.worktree()
        os.environ["MARKER"] = "kept"
        elsewhere = {
            "CLAUDE_CONFIG_DIR": "/elsewhere",
            "CODEX_HOME": "/elsewhere",
            "ENABLE_CLAUDEAI_MCP_SERVERS": "true",
            "CLAUDE_CODE_DISABLE_ARTIFACT": "0",
        }
        for inherited in ({}, elsewhere):
            os.environ.update(inherited)
            for name in ("claude-code", "codex"):
                with self.subTest(name=name, inherited=bool(inherited)):
                    author = self.session(linked, "--role", "author", name=name)
                    self.assertStarts(author, name)
                    self.assertStarts(self.reviewer(linked, name=name), name)

    def test_an_image_entry_changes_no_installed_file(self):
        self.install()
        before = self.snapshot()
        image = {"reference": "ghcr.io/samata-ml/x", "digest": f"sha256:{'0' * 64}"}
        self.set_lock(self.first.lock(image=image))
        self.install()
        after = self.snapshot()
        del before["state.json"], after["state.json"]
        self.assertEqual(after, before)

    def assertVerifyFails(self, image: dict, message: str) -> None:
        self.set_lock(self.first.lock(image=image))
        code, out, err = self.run_main("verify")
        self.assertEqual(code, 1, err)
        self.assertIn(message, err)
        self.assertFalse(json.loads(out)["ok"])

    def test_verify_checks_the_image_digest_platforms_and_signature(self):
        image = self.publish_image("good")
        self.set_lock(self.first.lock(image=image))
        code, out, err = self.run_main("verify")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["image"], image)
        [(verified, environment)] = self.verified
        self.assertEqual(verified, f"ghcr.io/samata-ml/x@{image['digest']}")
        self.assertEqual(environment["HOME"], str(self.workflow / "tools" / "home"))

        for arch in ("amd64", "arm64"):
            with self.subTest(only=arch):
                self.assertVerifyFails(self.publish_image(arch, (arch,)), "the image index lacks")
        other = image | {"digest": f"sha256:{'0' * 64}"}
        self.indexes[other["digest"]] = self.indexes[image["digest"]]
        self.assertVerifyFails(other, "does not have the locked digest")
        forged = self.publish_image("forged", identity="someone else")
        self.assertVerifyFails(forged, "image signature verification failed")
        unsigned = self.publish_image("unsigned")
        del self.signatures[f"ghcr.io/samata-ml/x@{unsigned['digest']}"]
        self.assertVerifyFails(unsigned, "image signature verification failed")

    def test_reverting_the_lock_restores_the_bundle_and_the_image_pin_together(self):
        old, new = self.publish_image("old"), self.publish_image("new")
        self.set_lock(self.first.lock(image=old))
        save(self.repo)
        self.set_lock(self.second.lock(image=new))
        save(self.repo)
        self.install()
        git(self.repo, "revert", "--no-edit", "HEAD")
        self.install()
        code, out, err = self.run_main("verify")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual((result["commit"], result["image"]), (self.first.commit, old))
        state = json.loads((self.workflow / "state.json").read_bytes())
        self.assertEqual(state["commit"], self.first.commit)

    def test_install_refuses_an_unignored_workflow_directory(self):
        write(self.repo, ".gitignore", ".worktrees/\n")
        code, _, err = self.run_main("install")
        self.assertEqual(code, 1)
        self.assertIn("is not ignored", err)
        self.assertFalse(self.workflow.exists())

    def test_one_install_serves_linked_worktrees_and_author_needs_a_matching_lock(self):
        linked = self.worktree()
        self.install(cwd=linked)
        self.assertTrue(self.launcher.is_file())
        self.assertFalse((linked / ".workflow").exists())
        self.assertStarts(self.session(linked, "--role", "author"))

        self.set_lock(self.first.lock(skills=["alpha"]), linked)
        self.assertRefuses(self.session(linked, "--role", "author"), "lockSha256", "run install")

    def test_a_clone_without_a_dot_git_common_directory_is_refused(self):
        separate = self.base / "separate"
        git(self.base, "init", "--quiet", "--template=", "--separate-git-dir", "store", "separate")
        code, _, err = self.run_main("install", cwd=separate)
        self.assertEqual(code, 2, err)
        self.assertIn("not named .git", err)

    def test_usage_errors_exit_2_and_never_start_the_client(self):
        self.install()
        for options in (
            ("--role", "reviewer"),
            ("--role", "reviewer", "--reviewed-ref", "absent"),
            ("--role", "author", "--reviewed-ref", "HEAD"),
            ("--role", "author", "--trusted-ref", "absent"),
        ):
            with self.subTest(options=options):
                self.assertRefuses(self.session(self.repo, *options), code=2)

        for options in (("--role", "author"), ("--role", "reviewer", "--reviewed-ref", "HEAD")):
            for name in (None, "antigravity", "claude"):
                with self.subTest(options=options, client=name):
                    result = self.session(self.repo, *options, name=name)
                    self.assertRefuses(result, "claude-code", "codex", code=2)

    def test_tracked_workflow_content_is_refused_by_every_command(self):
        self.install()
        linked = self.worktree()
        tracked = ".workflow/profile/.claude/settings.json"

        def refused_everywhere(*trusted: str) -> None:
            for cwd in (self.repo, linked):
                for command in ("install", "verify"):
                    code, _, err = self.run_main(command, *trusted, cwd=cwd)
                    self.assertEqual(code, 1, err)
                    self.assertIn(tracked, err)
                self.assertRefuses(self.session(cwd, "--role", "author", *trusted), tracked)
                self.assertRefuses(
                    self.session(cwd, "--role", "reviewer", "--reviewed-ref", "HEAD", *trusted),
                    tracked,
                )

        git(self.repo, "checkout", "--quiet", "-b", "tracks-profile")
        write(self.repo, tracked, "{}\n")
        save(self.repo, tracked)
        refused_everywhere()
        git(self.repo, "checkout", "--quiet", "main")
        refused_everywhere("--trusted-ref", "tracks-profile")
        code, _, err = self.run_main("verify", "--trusted-ref", "absent")
        self.assertEqual(code, 2, err)


class TrustedLauncherTests(AdopterCase):
    def setUp(self):
        super().setUp()
        self.install()

    def test_only_the_installed_launcher_starts_a_reviewer(self):
        linked = self.worktree()
        self.assertStarts(self.reviewer(linked))

        self.assertRefuses(self.reviewer(linked, script=linked / COPY), str(self.launcher))

        write(linked, COPY, "import os, sys\nos.execv(sys.executable, sys.argv[-3:])\n")
        self.set_lock(self.first.lock(skills=["alpha"]), linked)
        self.assertRefuses(self.reviewer(linked), COPY, LOCK)

    def test_a_launcher_or_lock_that_differs_from_the_install_is_refused(self):
        linked = self.worktree()
        content = self.launcher.read_bytes()
        state_path = self.workflow / "state.json"
        state = json.loads(state_path.read_bytes())

        self.launcher.write_bytes(content + b"# changed\n")
        self.assertRefuses(self.reviewer(linked), "differs from the installed one")
        # A matching state digest does not excuse a mismatch with the bundle manifest.
        changed = state | {"launcherSha256": sha256(self.launcher.read_bytes())}
        state_path.write_text(json.dumps(changed), encoding="utf-8")
        self.assertRefuses(self.reviewer(linked), "differs from the installed one")
        self.launcher.write_bytes(content)
        self.assertRefuses(self.reviewer(linked), "differs from the installed one")
        state_path.write_text(json.dumps(state), encoding="utf-8")
        self.assertStarts(self.reviewer(linked))

        self.set_lock(self.second.lock())
        save(self.repo)
        self.assertRefuses(self.reviewer(linked), "does not match the lock")
        git(self.repo, "rm", "--quiet", LOCK)
        save(self.repo)
        self.assertRefuses(self.reviewer(linked), "does not track")


class SkillDirectoryTests(AdopterCase):
    def setUp(self):
        super().setUp()
        self.install()
        self.linked = self.worktree()
        self.claude = self.profile / ".claude"
        self.settings = self.claude / "settings.json"

    def assertBothRolesRefuse(self, client: str, path: Path) -> None:
        for result in (
            self.session(self.linked, "--role", "author", name=client),
            self.reviewer(self.linked, name=client),
        ):
            self.assertRefuses(result, str(path))

    def assertBothRolesStart(self, client: str) -> None:
        self.assertStarts(self.session(self.linked, "--role", "author", name=client), client)
        self.assertStarts(self.reviewer(self.linked, name=client), client)

    def test_anything_but_a_managed_link_in_a_skill_directory_is_refused(self):
        for client, directory in (("claude-code", ".claude"), ("codex", ".agents")):
            skills = self.profile / directory / "skills"
            installed = self.workflow / "bundle" / self.first.commit / "global-skills"
            for name, target in (
                ("synced", None),
                (".DS_Store", ""),
                ("outside", self.repo / "docs"),
                ("alias", installed / "alpha"),
            ):
                with self.subTest(client=client, name=name):
                    path = skills / name
                    if target is None:
                        path.mkdir()
                    elif target:
                        path.symlink_to(target)
                    else:
                        path.write_text("x\n", encoding="utf-8")
                    self.assertBothRolesRefuse(client, path)
                    self.install()
                    # install prunes a link into its own bundles and deletes nothing else.
                    pruned = name == "alias"
                    self.assertEqual(os.path.lexists(path), not pruned)
                    if pruned:
                        continue
                    if target is None:
                        path.rmdir()
                    else:
                        path.unlink()
            with self.subTest(client=client, name="retargeted"):
                (skills / "alpha").unlink()
                (skills / "alpha").symlink_to(installed / "beta")
                self.assertBothRolesRefuse(client, skills / "alpha")
                self.install()
            self.assertBothRolesStart(client)

    def test_synced_plugins_and_a_missing_opt_out_refuse_claude_code(self):
        synced = self.claude / "plugins/synced"
        synced.mkdir(parents=True)
        self.assertBothRolesRefuse("claude-code", synced)
        self.assertBothRolesStart("codex")
        self.install()
        self.assertTrue(synced.is_dir())
        synced.rmdir()

        both = dict(install_workflow.PROFILE_SETTINGS)
        without = {key: value for key, value in both.items() if key != "enableArtifact"}
        for label, text in (
            ("malformed", "{"),
            ("not an object", "[]"),
            ("no keys", "{}"),
            ("one key", '{"syncClaudeAiSkills": false}'),
            ("only the sync keys", '{"syncClaudeAiSkills": false, "syncClaudeAiPlugins": false}'),
            ("skills on", json.dumps(both | {"syncClaudeAiSkills": True})),
            ("plugins on", json.dumps(both | {"syncClaudeAiPlugins": True})),
            ("not a boolean", json.dumps(both | {"syncClaudeAiSkills": 0})),
            ("connectors on", json.dumps(both | {"disableClaudeAiConnectors": False})),
            ("connectors as text", json.dumps(both | {"disableClaudeAiConnectors": "true"})),
            ("artifact on", json.dumps(both | {"enableArtifact": True})),
            ("no artifact key", json.dumps(without)),
        ):
            with self.subTest(label):
                self.settings.write_text(text, encoding="utf-8")
                self.assertBothRolesRefuse("claude-code", self.settings)
                self.install()
                self.assertEqual(self.settings.read_text(encoding="utf-8"), text)
        with self.subTest("missing"):
            self.settings.unlink()
            self.assertBothRolesRefuse("claude-code", self.settings)
        self.settings.write_text(json.dumps(both | {"theme": "dark"}), encoding="utf-8")
        self.assertBothRolesStart("claude-code")

    def test_the_codex_profile_must_turn_account_apps_and_plugins_off(self):
        config = self.profile / ".codex/config.toml"
        installed = config.read_text(encoding="utf-8")
        self.assertBothRolesStart("codex")
        for label, text in (
            ("malformed", "[features\n"),
            ("no features", "[tui]\nx = 1\n"),
            ("features not a table", "features = 1\n"),
            ("apps on", "[features]\napps = true\nplugins = false\nremote_plugin = false\n"),
            ("plugins on", "[features]\napps = false\nplugins = true\nremote_plugin = false\n"),
            (
                "remote_plugin on",
                "[features]\napps = false\nplugins = false\nremote_plugin = true\n",
            ),
            ("apps missing", "[features]\nplugins = false\nremote_plugin = false\n"),
            ("plugins missing", "[features]\napps = false\nremote_plugin = false\n"),
            (
                "text, not a boolean",
                '[features]\napps = false\nplugins = "false"\nremote_plugin = false\n',
            ),
            ("connectors alias", installed + "connectors = true\n"),
        ):
            with self.subTest(label):
                config.write_text(text, encoding="utf-8")
                self.assertBothRolesRefuse("codex", config)
                self.install()
                self.assertEqual(config.read_text(encoding="utf-8"), text)
        with self.subTest("missing"):
            config.unlink()
            self.assertBothRolesRefuse("codex", config)
        config.write_text(
            installed + 'connectors = false\n\n[projects."/x"]\ntrust_level = "trusted"\n',
            encoding="utf-8",
        )
        self.assertBothRolesStart("codex")
        self.assertBothRolesStart("claude-code")

    def test_cached_codex_plugins_refuse_and_are_never_deleted(self):
        cache = self.profile / ".codex/plugins/cache"
        cache.mkdir(parents=True)
        self.assertBothRolesStart("codex")
        plugin = cache / "openai-curated-remote"
        write(plugin, "google-drive/0.1.32/skills/google-docs/SKILL.md", "# docs\n")
        self.assertBothRolesRefuse("codex", plugin)
        self.assertBothRolesStart("claude-code")
        self.install()
        self.assertTrue((plugin / "google-drive/0.1.32/skills/google-docs/SKILL.md").is_file())

    def test_project_codex_configuration_on_the_path_is_checked(self):
        deep = self.linked / "sub" / "deep"
        deep.mkdir(parents=True)
        for where in (self.linked, self.linked / "sub"):
            config = where / ".codex" / "config.toml"
            for label, text in (
                ("apps on", "[features]\napps = true\n"),
                ("plugins on", "[features]\nplugins = true\n"),
                ("remote_plugin on", "[features]\nremote_plugin = true\n"),
                ("connectors alias", "[features]\napps = false\nconnectors = true\n"),
                ("malformed", "[features\n"),
                ("features not a table", "features = 1\n"),
            ):
                with self.subTest(where=where.name, case=label):
                    write(where, ".codex/config.toml", text)
                    author = self.session(deep, "--role", "author", name="codex")
                    self.assertRefuses(author, str(config))
                    claude = self.session(deep, "--role", "author", name="claude-code")
                    self.assertStarts(claude, "claude-code")
            for text in (
                "[features]\napps = false\nplugins = false\nremote_plugin = false\n",
                "[tui]\nx = 1\n",
            ):
                write(where, ".codex/config.toml", text)
                self.assertStarts(self.session(deep, "--role", "author", name="codex"), "codex")
            config.unlink()
        # A subdirectory that is not on the path to the current directory is not loaded.
        write(self.linked, "other/.codex/config.toml", "[features]\napps = true\n")
        self.assertStarts(self.session(deep, "--role", "author", name="codex"), "codex")

    def test_a_reviewer_refuses_a_project_codex_configuration_the_trusted_ref_tracks(self):
        write(self.repo, ".codex/config.toml", "[features]\nconnectors = true\n")
        save(self.repo)
        linked = self.worktree("tracked")
        self.assertRefuses(
            self.reviewer(linked, name="codex"), str(linked / ".codex" / "config.toml")
        )

    def test_codex_must_report_its_effective_features_as_off(self):
        log = self.base / "features.log"
        os.environ["FAKE_FEATURES_LOG"] = str(log)
        self.assertBothRolesStart("codex")
        calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(calls, [[str(self.linked), f"{self.profile}/.codex"]] * 2)
        for label, variables in (
            ("apps on", {"FAKE_FEATURES": "apps s true\nplugins s false\nremote_plugin s false"}),
            (
                "plugins on",
                {"FAKE_FEATURES": "apps s false\nplugins s true\nremote_plugin s false"},
            ),
            (
                "remote_plugin on",
                {"FAKE_FEATURES": "apps s false\nplugins s false\nremote_plugin s true"},
            ),
            ("plugins line missing", {"FAKE_FEATURES": "apps s false\nremote_plugin s false"}),
            ("a line missing", {"FAKE_FEATURES": "apps stable false"}),
            ("non-zero exit", {"FAKE_FEATURES_EXIT": "3"}),
        ):
            with self.subTest(label):
                os.environ.update(variables)
                self.assertBothRolesRefuse("codex", f"{CLIENT[0]} features list")
                for key in variables:
                    del os.environ[key]
        log.unlink()
        self.assertBothRolesStart("claude-code")
        self.assertFalse(log.exists())

    def test_the_effective_features_check_times_out(self):
        environment = {**os.environ, "FAKE_FEATURES_SLEEP": "5"}
        with mock.patch.object(install_workflow, "FEATURES_TIMEOUT", 0.5):
            found = install_workflow.codex_effective_findings(CLIENT[0], environment)
        self.assertEqual(len(found), 1)
        self.assertIn("could not report its features", found[0][1])

    def test_a_claude_code_reviewer_is_told_about_built_in_mods(self):
        reviewer = self.reviewer(self.linked, name="claude-code")
        self.assertStarts(reviewer, "claude-code")
        self.assertIn(install_workflow.BUILT_IN_NOTE, reviewer.stderr)
        self.assertIn("easel", install_workflow.BUILT_IN_NOTE)
        for result in (
            self.session(self.linked, "--role", "author", name="claude-code"),
            self.reviewer(self.linked, name="codex"),
        ):
            self.assertNotIn(install_workflow.BUILT_IN_NOTE, result.stderr)

    def test_codex_sessions_need_tomllib(self):
        clone = install_workflow.Clone(self.linked)
        with mock.patch.dict(sys.modules, {"tomllib": None}):
            found = install_workflow.codex_profile_findings(clone)
        self.assertIn("Codex sessions need Python 3.11 or later", found[0][1])

    def test_a_skill_directory_replaced_by_a_link_is_refused(self):
        own = self.claude / "skills"
        shutil.rmtree(own)
        own.symlink_to(self.profile / ".agents/skills")
        self.assertBothRolesRefuse("claude-code", own)

    def test_content_in_the_claude_skill_directory_does_not_reach_codex(self):
        write(self.claude, "skills/synced/org/docs/SKILL.md", "# docs\n")
        self.assertFalse((self.profile / ".agents/skills/synced").exists())
        self.assertBothRolesRefuse("claude-code", self.claude / "skills/synced")
        self.assertBothRolesStart("codex")


class GuardTests(AdopterCase):
    def setUp(self):
        super().setUp()
        # A submodule entry in the trusted tree; its directory stays empty on checkout.
        git(self.repo, "update-index", "--add", "--cacheinfo", f"160000,{self.main},vendor/lib")
        git(self.repo, "commit", "--quiet", "-m", "Submodule")
        (self.repo / "vendor/lib").mkdir(parents=True)
        self.main = git(self.repo, "rev-parse", "HEAD")
        self.install()

    def assertBothRoles(self, linked: Path, *fragments: str, reviewed: str = "HEAD") -> None:
        """The reviewer is refused naming `fragments`; an author starts there."""
        self.assertRefuses(self.reviewer(linked, reviewed), *fragments)
        self.assertStarts(self.session(linked, "--role", "author"))

    def change(self, linked: Path, kind: str, name: str, value: str = "changed\n") -> None:
        path = linked / name
        if kind == "write":
            write(linked, name, value)
        elif kind == "link":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink(missing_ok=True)
            path.symlink_to(value)
        else:
            git(linked, "update-index", "--add", "--cacheinfo", f"160000,{value},{name}")

    def commit_case(self, linked: Path, kind: str, name: str, *value: str) -> str:
        self.change(linked, kind, name, *value)
        if kind != "gitlink":
            git(linked, "add", "--force", name)
        git(linked, "commit", "--quiet", "-m", "Case")
        return git(linked, "rev-parse", "HEAD")

    def test_unguarded_committed_changes_start(self):
        linked = self.worktree()
        self.commit_case(linked, "write", "src/a.py", "a = 2\n")
        self.commit_case(linked, "write", "docs/notes.md")
        self.assertStarts(self.reviewer(linked))

    def test_committed_guarded_changes_are_refused(self):
        cases = (
            ("write", ".mcp.json"),
            ("write", ".claude/settings.json"),
            ("write", ".githooks/pre-commit"),
            ("write", ".github/workflows/x.yml"),
            ("write", ".agents/skills/x/SKILL.md"),
            ("write", ".agent/rules/x.md"),
            ("write", "docs/AGENTS.md"),
            ("write", "sub/claude.md"),
            ("write", "AGENTS.md"),
            ("link", "CLAUDE.md", "docs/notes.md"),
            ("link", "docs/up", ".."),
            ("gitlink", "vendor/lib", "1" * 40),
        )
        for kind, name, *value in cases:
            with self.subTest(name=name, kind=kind):
                linked = self.worktree()
                self.commit_case(linked, kind, name, *value)
                self.assertBothRoles(linked, name, "R2")

        with self.subTest("link replaced by a file"):
            linked = self.worktree()
            (linked / "CLAUDE.md").unlink()
            self.commit_case(linked, "write", "CLAUDE.md")
            self.assertBothRoles(linked, "CLAUDE.md", "R2")

        with self.subTest("tracked workflow content"):
            linked = self.worktree()
            name = ".workflow/profile/.claude/settings.json"
            self.commit_case(linked, "write", name)
            self.assertRefuses(self.reviewer(linked), name)

    def test_uncommitted_guarded_changes_are_refused(self):
        for name in ("AGENTS.md", "sub/AGENTS.md", ".claude/commands/x.md"):
            with self.subTest(name=name):
                linked = self.worktree()
                write(linked, name, "changed\n")
                self.assertBothRoles(linked, name, "R1")

        with self.subTest("untracked unguarded symlink"):
            linked = self.worktree()
            (linked / "src/link").symlink_to("a.py")
            self.assertBothRoles(linked, "src/link", "R1")

    def test_unguarded_ignored_and_other_worktree_changes_start(self):
        linked = self.worktree()
        write(linked, "src/a.py", "a = 2\n")
        write(linked, ".claude/settings.local.json", "{}\n")
        write(linked, "node_modules/x/CLAUDE.md", "x\n")
        other = linked / ".claude/worktrees/other"
        git(linked, "worktree", "add", "--quiet", "--detach", str(other), "HEAD")
        write(other, "AGENTS.md", "changed\n")
        self.assertStarts(self.reviewer(linked))

    def test_uncommitted_submodule_changes_are_refused(self):
        with self.subTest("staged addition"):
            linked = self.worktree()
            self.change(linked, "gitlink", "vendor/new", self.main)
            self.assertBothRoles(linked, "vendor/new", "R1")

        with self.subTest("checked-out commit"):
            linked = self.worktree()
            nested = linked / "vendor/lib"
            if nested.exists():
                nested.rmdir()
            init(nested)
            save(nested)
            self.assertBothRoles(linked, "vendor/lib", "R1")

    def test_trusted_links_must_name_guarded_files(self):
        for target, starts in (
            ("AGENTS.md", True),
            ("docs/notes.md", False),
            ("../AGENTS.md", False),
            (".claude", False),
        ):
            with self.subTest(target=target):
                (self.repo / "CLAUDE.md").unlink()
                (self.repo / "CLAUDE.md").symlink_to(target)
                git(self.repo, "add", "CLAUDE.md")
                git(self.repo, "commit", "--quiet", "--allow-empty", "-m", "Link")
                linked = self.worktree()
                if starts:
                    self.assertStarts(self.reviewer(linked))
                else:
                    self.assertBothRoles(linked, "CLAUDE.md", "R3")

    def test_the_enclosing_primary_checkout_is_checked(self):
        linked = self.worktree()
        above = str(self.repo / "AGENTS.md")

        git(self.repo, "checkout", "--quiet", "-b", "primary-change")
        write(self.repo, "AGENTS.md", "changed\n")
        git(self.repo, "commit", "--quiet", "-am", "Primary")
        self.assertBothRoles(linked, above, "R4, R2")

        git(self.repo, "checkout", "--quiet", "main")
        write(self.repo, "AGENTS.md", "changed\n")
        self.assertBothRoles(linked, above, "R4, R1")

        git(self.repo, "checkout", "--quiet", "--", "AGENTS.md")
        write(self.repo, "src/a.py", "a = 2\n")
        self.assertStarts(self.reviewer(linked))

    def test_the_reviewed_ref_tip_is_checked_at_launch(self):
        for kind, name, *value in (
            ("write", "sub/CLAUDE.md"),
            ("write", ".claude/settings.json"),
            ("link", "src/link", "a.py"),
        ):
            with self.subTest(name=name):
                target = self.worktree("target")
                self.commit_case(target, kind, name, *value)
                session = self.worktree()
                self.assertBothRoles(session, name, "R2", reviewed="target")

        target = self.worktree("target")
        self.commit_case(target, "write", "src/a.py", "a = 2\n")
        session = self.worktree()
        self.assertStarts(self.reviewer(session, "target"))
        self.commit_case(session, "write", "AGENTS.md")
        self.assertBothRoles(session, "AGENTS.md", "R2", reviewed="target")

    def test_a_branch_lagging_a_guarded_trusted_change_must_be_rebased(self):
        linked = self.worktree()
        self.commit_case(linked, "write", "src/a.py", "a = 2\n")
        write(self.repo, ".github/workflows/x.yml", "on: pull_request\n")
        git(self.repo, "commit", "--quiet", "-am", "Trusted")
        self.assertBothRoles(linked, ".github/workflows/x.yml", "R2")
        git(linked, "rebase", "--quiet", "main")
        self.assertStarts(self.reviewer(linked))


class ProductionSeamTests(unittest.TestCase):
    """The downloader and verifier that the installer uses outside the tests."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()

    def test_download_copies_the_bytes_of_a_url(self):
        source = self.base / "asset"
        source.write_bytes(b"x" * 200_000)
        install_workflow.download(source.as_uri(), self.base / "copy")
        self.assertEqual((self.base / "copy").read_bytes(), source.read_bytes())

    def test_the_image_verifier_runs_cosign_verify_with_the_locked_identity(self):
        cosign = self.base / "cosign"
        record = self.base / "record"
        cosign.write_text(
            f'#!/bin/sh\necho "$HOME $*" > "{record}"\nexit "$STATUS"\n', encoding="utf-8"
        )
        cosign.chmod(0o755)
        environment = {"HOME": str(self.base), "STATUS": "0"}
        signer, image = install_workflow.SIGNER, f"ghcr.io/o/r@sha256:{'0' * 64}"
        install_workflow.verify_signature(cosign, image, signer, environment)
        self.assertEqual(
            record.read_text(encoding="utf-8").strip(),
            f"{self.base} verify --certificate-identity {signer['identity']} "
            f"--certificate-oidc-issuer {signer['issuer']} {image}",
        )
        with self.assertRaisesRegex(install_workflow.Refused, "signature verification failed"):
            install_workflow.verify_signature(cosign, image, signer, environment | {"STATUS": "1"})

    def test_the_registry_fetch_takes_an_anonymous_token_when_challenged(self):
        challenge = 'Bearer realm="https://ghcr.io/token",service="ghcr.io"'
        requests = []

        def urlopen(request, timeout):
            requests.append(request)
            if len(requests) == 1:
                headers = {"WWW-Authenticate": challenge}
                raise urllib.error.HTTPError(request.full_url, 401, "no", headers, None)
            return io.BytesIO(b'{"token": "anonymous"}' if len(requests) == 2 else b"index")

        with mock.patch("urllib.request.urlopen", urlopen):
            data = install_workflow.image_manifest("ghcr.io/o/r", "sha256:abc")
        self.assertEqual(data, b"index")
        self.assertEqual(
            [request.full_url for request in requests],
            [
                "https://ghcr.io/v2/o/r/manifests/sha256:abc",
                "https://ghcr.io/token?scope=repository%3Ao%2Fr%3Apull&service=ghcr.io",
                "https://ghcr.io/v2/o/r/manifests/sha256:abc",
            ],
        )
        self.assertIsNone(requests[1].get_header("Authorization"))
        self.assertEqual(requests[2].unredirected_hdrs["Authorization"], "Bearer anonymous")

    def test_a_registry_challenge_without_https_is_refused(self):
        with self.assertRaisesRegex(install_workflow.Refused, "no anonymous HTTPS token"):
            install_workflow.registry_token('Bearer realm="http://ghcr.io/token"', "o/r")

    def test_the_verifier_runs_cosign_with_the_locked_identity_and_given_environment(self):
        cosign = self.base / "cosign"
        record = self.base / "record"
        cosign.write_text(
            f'#!/bin/sh\necho "$HOME $TUF_ROOT $*" > "{record}"\nexit "$STATUS"\n',
            encoding="utf-8",
        )
        cosign.chmod(0o755)
        bundle, attestation = self.base / "bundle", self.base / "attestation"
        environment = {"HOME": "/home/x", "TUF_ROOT": "/tuf/x", "STATUS": "0"}
        signer = install_workflow.SIGNER
        install_workflow.verify_attestation(cosign, bundle, attestation, signer, environment)
        self.assertEqual(
            record.read_text(encoding="utf-8").strip(),
            f"/home/x /tuf/x verify-blob-attestation --bundle {attestation} "
            f"--certificate-identity {signer['identity']} "
            f"--certificate-oidc-issuer {signer['issuer']} --type slsaprovenance1 {bundle}",
        )
        with self.assertRaisesRegex(install_workflow.Refused, "attestation verification failed"):
            install_workflow.verify_attestation(
                cosign, bundle, attestation, signer, environment | {"STATUS": "1"}
            )


class PatternTests(unittest.TestCase):
    def test_consumer_adoption_lists_exactly_the_guarded_patterns(self):
        text = ADOPTION.read_text(encoding="utf-8")
        block = text.split("<!-- guarded-patterns -->", 1)[1].split("```")[1]
        self.assertEqual(tuple(block.split()[1:]), install_workflow.GUARDED_PATTERNS)

    def test_consumer_adoption_reproduces_the_client_environments(self):
        text = ADOPTION.read_text(encoding="utf-8")
        table = text.split("<!-- client-environments -->", 1)[1].strip().split("\n\n")[0]
        rows = [
            [cell.strip().strip("`") for cell in line.strip("|").split("|")]
            for line in table.splitlines()
        ]
        header, _, *body = rows
        documented = {row[0]: dict(zip(header[1:], row[1:], strict=True)) for row in body}
        expected = {
            client: {
                key: "inherited" if value is None else value.replace("{profile}", "<profile>")
                for key, value in variables.items()
            }
            for client, variables in install_workflow.CLIENT_ENVIRONMENTS.items()
        }
        self.assertEqual(documented, expected)

    def test_consumer_adoption_names_every_path_outside_the_profile(self):
        text = ADOPTION.read_text(encoding="utf-8")
        section = text.split("### Paths outside the profile", 1)[1].split("\n### ", 1)[0]
        for path in OUTSIDE_PROFILE:
            with self.subTest(path=path):
                self.assertIn(f"`{path}`", section)
        self.assertNotRegex(text, r"(?i)unset[^.]*(CLAUDE_CONFIG_DIR|CODEX_HOME)|env -u ")

    def test_consumer_adoption_reproduces_the_account_switches(self):
        text = ADOPTION.read_text(encoding="utf-8")
        block = text.split("<!-- profile-settings -->", 1)[1].split("```")[1]
        self.assertEqual(json.loads(block.split("\n", 1)[1]), install_workflow.PROFILE_SETTINGS)
        block = text.split("<!-- codex-features -->", 1)[1].split("```")[1]
        self.assertEqual(block.split("\n", 1)[1], install_workflow.CODEX_CONFIG)
        for name in (
            "ENABLE_CLAUDEAI_MCP_SERVERS",
            "CLAUDE_CODE_DISABLE_ARTIFACT",
            "plugins/cache/",
            "easel",
            "features.connectors",
            "certify_sessions.py",
            "Python 3.11",
            "no complete local package",
        ):
            with self.subTest(name=name):
                self.assertIn(name, text)

    def test_the_example_lock_is_valid(self):
        data = (HERE / "workflow.lock.example.json").read_bytes()
        self.assertEqual(install_workflow.parse_lock(data)["verifier"]["tool"], "cosign")


if __name__ == "__main__":
    unittest.main()
