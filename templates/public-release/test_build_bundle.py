import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_bundle  # noqa: E402
import scan_root  # noqa: E402
from export_snapshot import ExportFile  # noqa: E402

BUILD = Path(__file__).with_name("build_bundle.py").resolve()
ENVIRONMENT = {
    **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "PYTHONDONTWRITEBYTECODE": "1",
}
BUNDLE_SET = {
    "global-skills/alpha/SKILL.md": "# Alpha\n",
    "global-skills/alpha/references/note.md": "# Note\n\n[Skill](../SKILL.md)\n",
    "global-skills/alpha/scripts/run.py": "print('run')\n",
    "subagents/codebase-scout.md": "# Scout\n",
    "templates/public-release/install_workflow.py": "print('install')\n",
}
OUTSIDE = {
    "README.md": "# Readme\n",
    "global-skills/draft/notes.md": "# No skill file\n",
    "docs/guide.md": "# Guide\n",
}
BLOB_URL = "https://github.com/samata-ml/workflow/blob/"


class BuildBundleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.git("init", "--initial-branch=main", "--template=")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        for name, text in {**BUNDLE_SET, **OUTSIDE}.items():
            self.write(name, text)
        (self.repo / "global-skills/alpha/scripts/run.py").chmod(0o755)
        self.commit = self.save()

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args], cwd=self.repo, env=ENVIRONMENT, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def save(self) -> str:
        self.git("add", "--all")
        self.git("commit", "-m", "Fixture")
        return self.git("rev-parse", "HEAD")

    def build(self, source: str, name: str = "workflow-bundle.tar.gz"):
        bundle = self.base / "out" / name
        manifest = self.base / "out" / f"{name}.release.json"
        command = [sys.executable, str(BUILD), "--source", source]
        command += ["--bundle", str(bundle), "--release-manifest", str(manifest)]
        result = subprocess.run(
            command, cwd=self.repo, env=ENVIRONMENT, capture_output=True, text=True
        )
        return result, bundle, manifest

    def assertRefused(self, source: str, fragment: str) -> None:
        result, bundle, manifest = self.build(source)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(fragment, result.stderr)
        self.assertFalse(bundle.exists())
        self.assertFalse(manifest.exists())

    def test_bundle_holds_exactly_the_bundle_set_without_a_release_manifest_file(self):
        self.assertNotIn(
            "templates/public-release/manifest.json", self.git("ls-files").splitlines()
        )
        result, bundle, release = self.build(self.commit)
        self.assertEqual(result.returncode, 0, result.stderr)

        with tarfile.open(bundle, "r:gz") as archive:
            members = archive.getmembers()
            names = [member.name for member in members]
            self.assertEqual(names, sorted(names))
            files = {member.name: member for member in members if member.isfile()}
            self.assertTrue(all(member.isfile() or member.isdir() for member in members))
            self.assertEqual(set(files), {*BUNDLE_SET, "bundle-manifest.json"})
            commit_time = int(self.git("show", "--no-patch", "--format=%ct", self.commit))
            for member in members:
                self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, commit_time))
                self.assertIn(member.mode, {0o644, 0o755})
            self.assertEqual(files["global-skills/alpha/scripts/run.py"].mode, 0o755)
            listed = json.load(archive.extractfile("bundle-manifest.json"))

        self.assertEqual(listed["commit"], self.commit)
        self.assertEqual(listed["repository"], "samata-ml/workflow")
        self.assertEqual([entry["path"] for entry in listed["files"]], sorted(BUNDLE_SET))
        for entry in listed["files"]:
            content = (self.repo / entry["path"]).read_bytes()
            self.assertEqual(entry["sha256"], hashlib.sha256(content).hexdigest())

        document = json.loads(release.read_text(encoding="utf-8"))
        self.assertEqual(
            document,
            {
                "version": 1,
                "repository": "samata-ml/workflow",
                "commit": self.commit,
                "bundle": {
                    "asset": "workflow-bundle.tar.gz",
                    "sha256": hashlib.sha256(bundle.read_bytes()).hexdigest(),
                    "attestationAsset": "workflow-bundle.tar.gz.sigstore.json",
                },
                "signer": {
                    "identity": "https://github.com/samata-ml/workflow/.github/workflows/"
                    "publish-workflow.yml@refs/heads/main",
                    "issuer": "https://token.actions.githubusercontent.com",
                },
            },
        )

    def test_two_builds_are_byte_identical_with_an_anonymous_gzip_header(self):
        first_result, first, first_manifest = self.build(self.commit, "first.tar.gz")
        second_result, second, second_manifest = self.build(self.commit, "second-name.tgz")
        self.assertEqual((first_result.returncode, second_result.returncode), (0, 0))
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(first_manifest.read_bytes(), second_manifest.read_bytes())
        for path in (first, second):
            header = path.read_bytes()[:10]
            # Flag byte 0: no FNAME field follows; bytes 4 to 7 are MTIME.
            self.assertEqual(header[:4], b"\x1f\x8b\x08\x00")
            self.assertEqual(header[4:8], b"\x00\x00\x00\x00")
            with gzip.GzipFile(fileobj=io.BytesIO(path.read_bytes())) as stream:
                stream.read(1)
                self.assertEqual(stream.mtime, 0)

    def test_links_leaving_the_bundle_are_pinned_to_the_built_commit(self):
        template = (
            "[inline]({guide}#part) and [again]({guide})\r\n"
            "[angle](<{guide}>)\n"
            "[reference]: {guide}\n"
            "[root]({root})\n"
            "[spaced](<{spaced}>) `code` [after span]({guide})\n"
            "[bundled](SKILL.md) [url](https://example.invalid/a) [fragment](#part)\n"
            "`[span](../../docs/guide.md)`\n"
            "```\n[fenced](../../docs/guide.md)\n```\n"
        )
        relative = {
            "guide": "../../docs/guide.md",
            "root": "/docs/guide.md",
            "spaced": "../../docs/a b.md",
        }
        self.write("docs/a b.md", "# Spaced\n")
        self.write("global-skills/alpha/links.md", template.format(**relative))
        commit = self.save()
        status = self.git("status", "--porcelain", "--untracked-files=all")
        index = (self.repo / ".git/index").read_bytes()
        sources = {
            path: (self.repo / path).read_bytes() for path in self.git("ls-files").split("\n")
        }

        result, bundle, _ = self.build(commit)
        self.assertEqual(result.returncode, 0, result.stderr)
        with tarfile.open(bundle, "r:gz") as archive:
            content = archive.extractfile("global-skills/alpha/links.md").read()
            listed = json.load(archive.extractfile("bundle-manifest.json"))

        guide = f"{BLOB_URL}{commit}/docs/guide.md"
        expected = template.format(
            guide=guide, root=guide, spaced=f"{BLOB_URL}{commit}/docs/a%20b.md"
        ).encode("utf-8")
        self.assertEqual(content, expected)
        digests = {entry["path"]: entry["sha256"] for entry in listed["files"]}
        self.assertEqual(
            digests["global-skills/alpha/links.md"], hashlib.sha256(expected).hexdigest()
        )
        self.assertEqual(self.git("rev-parse", "HEAD"), commit)
        self.assertEqual((self.repo / ".git/index").read_bytes(), index)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), status)
        for path, original in sources.items():
            self.assertEqual((self.repo / path).read_bytes(), original, path)

    def test_links_that_cannot_be_pinned_stay_and_fail_the_scan(self):
        targets = (
            "../../docs/absent.md",
            "../../docs",
            "../../docs/guide.md?raw=1",
            "../../../outside.md",
        )
        for target in targets:
            with self.subTest(target=target):
                self.write("global-skills/alpha/links.md", f"[link]({target})\n")
                result, bundle, _ = self.build(self.save())
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("[broken-link]", result.stderr)
                self.assertIn(f"does not resolve in the root: {target}\n", result.stderr)
                self.assertFalse(bundle.exists())

    def test_symlink_in_the_bundle_set_is_refused(self):
        (self.repo / "global-skills/alpha/link.md").symlink_to("SKILL.md")
        self.assertRefused(self.save(), "unsafe copied symlink")

    def test_scan_finding_is_refused(self):
        self.write("global-skills/alpha/broken.md", "[Missing](absent.md)\n")
        self.assertRefused(self.save(), "[broken-link]")

    def test_commit_without_the_scout_or_a_skill_is_refused(self):
        self.git("rm", "--quiet", "subagents/codebase-scout.md")
        self.assertRefused(self.save(), "does not track bundle files")
        self.git("rm", "--quiet", "global-skills/alpha/SKILL.md")
        self.assertRefused(self.save(), "has no global-skills")

    def test_abbreviated_source_is_refused(self):
        self.assertRefused(self.commit[:12], "full Git commit ID")

    def test_file_outside_the_bundle_set_is_not_packed(self):
        with self.assertRaisesRegex(ValueError, "not a regular bundle-set file"):
            build_bundle.pack(
                [ExportFile("docs/guide.md", "100644", b"# Guide\n")], {"alpha"}, self.commit, 0
            )


class RealTreeBundleTests(unittest.TestCase):
    """Build this repository's own `HEAD`, so a shipped link that no rewrite can fix fails."""

    def git(self, *args: str) -> bytes:
        result = subprocess.run(
            ["git", *args], cwd=self.root, env=self.environment, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_head_commit_builds_with_pinned_links_and_no_findings(self):
        # The user's Git configuration stays, so a checkout's `safe.directory` applies.
        self.environment = {
            key: value for key, value in os.environ.items() if not key.startswith("GIT_")
        }
        self.environment["PYTHONDONTWRITEBYTECODE"] = "1"
        self.root = BUILD.parent
        self.root = Path(os.fsdecode(self.git("rev-parse", "--show-toplevel").rstrip(b"\n")))
        commit = self.git("rev-parse", "HEAD").decode("ascii").strip()
        tracked = set(
            self.git("ls-tree", "-r", "-z", "--name-only", commit).decode("utf-8").split("\0")
        )
        url = re.compile(re.escape(BLOB_URL) + r"[^\s)>\]`\"']+")

        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            command = [sys.executable, str(BUILD), "--source", commit]
            command += ["--bundle", str(base / "bundle.tar.gz")]
            command += ["--release-manifest", str(base / "release.json")]
            result = subprocess.run(
                command, cwd=self.root, env=self.environment, capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            extracted = base / "bundle"
            with tarfile.open(base / "bundle.tar.gz", "r:gz") as archive:
                archive.extractall(extracted, filter="data")
            self.assertEqual(scan_root.scan_root(extracted), [])
            listed = json.loads((extracted / "bundle-manifest.json").read_bytes())
            self.assertEqual(listed["commit"], commit)

            rewritten = 0
            for entry in listed["files"]:
                path = entry["path"]
                content = (extracted / path).read_bytes()
                original = self.git("cat-file", "blob", f"{commit}:{path}")
                if content == original:
                    continue
                before = url.findall(original.decode("utf-8"))
                added = [
                    link for link in url.findall(content.decode("utf-8")) if link not in before
                ]
                self.assertTrue(added, path)
                rewritten += len(added)
                for link in added:
                    pinned, _, name = link.removeprefix(BLOB_URL).partition("/")
                    self.assertEqual(pinned, commit, link)
                    self.assertIn(unquote(name.partition("#")[0]), tracked, link)
            self.assertGreater(rewritten, 0)


if __name__ == "__main__":
    unittest.main()
