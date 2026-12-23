import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import scan_root

SCANNER = Path(scan_root.__file__).resolve()
FAKE_HOME = "/" + "fixture-home/someone"


def secret() -> str:
    return "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2"


class ScanRootTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve() / "root"
        self.root.mkdir()

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def scan(self, *private: str):
        with mock.patch.object(scan_root, "home_directories", return_value={FAKE_HOME}):
            return scan_root.scan_root(self.root, list(private))

    def only(self, scan: str, name: str, line: int, *private: str) -> None:
        findings = self.scan(*private)
        self.assertEqual(
            [(f.path, f.line, f.scan) for f in findings], [(name, line, scan)], findings
        )

    def test_clean_root_passes(self):
        self.write(
            "README.md", "# Title\n\n[Guide](docs/guide.md#top)\n[Site](https://example.test/a)\n"
        )
        self.write("docs/guide.md", "Back to [readme](../README.md).\n")
        self.write("src/example.txt", "Use /Users/me/project or /home/dev/project here.\n")
        self.assertEqual(self.scan(), [])

    def test_secrets_are_named_by_file_and_line_without_the_value(self):
        self.write("a.txt", "ok\n" + f"TOKEN={secret()}\n")
        self.only("secret", "a.txt", 2)
        self.assertNotIn(secret(), str(self.scan()[0]))
        for prefix in ("gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "npm_"):
            self.write("a.txt", prefix + "Z9y8X7w6V5u4T3s2R1q0P9o8\n")
            self.only("secret", "a.txt", 1)
        self.write("a.txt", "npm_short and ghp_tooshort\n")
        self.assertEqual(self.scan(), [])
        self.write("a.txt", "id " + "AKIA" + "0123456789ABCDEF" + "\n")
        self.only("secret", "a.txt", 1)
        self.write("a.txt", "-----BEGIN " + "RSA PRIVATE KEY-----\n")
        self.only("secret", "a.txt", 1)
        self.write("a.txt", "-----BEGIN " + "PRIVATE KEY-----\n")
        self.only("secret", "a.txt", 1)

    def test_private_paths_from_option_and_home(self):
        prefix = "/" + "srv/private-checkout/"
        self.write("a.txt", "x\ny " + prefix + "file\n")
        self.only("private-path", "a.txt", 2, prefix)
        self.assertEqual(self.scan(), [])
        self.write("a.txt", f"see {FAKE_HOME}/notes\n")
        self.only("private-path", "a.txt", 1)
        self.write("a.txt", f"see {FAKE_HOME}-other/notes\n")
        self.assertEqual(self.scan(), [])

    def test_home_directory_is_resolved_from_the_environment(self):
        home = "/" + "fixture-environment-home/user"
        self.write("a.txt", f"{home}/x\n")
        environment = {**os.environ, "HOME": home}
        result = subprocess.run(
            [sys.executable, str(SCANNER), str(self.root)],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("a.txt:1: [private-path]", result.stderr)

    def test_citations_and_long_digests(self):
        self.write("a.md", "See " + "workflow@" + "0123456789abcdef" * 2 + "01234567\n")
        self.only("citation", "a.md", 1)
        self.write("a.md", "See " + "owner/repo@" + "abcdef1" + " and " + "web-ml@" + "ABCDEF12\n")
        self.assertEqual(len(self.scan()), 1)
        self.write("a.md", "pin " + "plugin@" + "0123456789abcdef" * 4 + "\n")
        self.assertEqual(self.scan(), [])
        self.write("a.md", "version pkg@1.2.3 and user@example.test\n")
        self.assertEqual(self.scan(), [])

    def test_full_sha_uses_pins_are_exempt_in_yaml_only(self):
        sha = "0123456789abcdef" * 2 + "01234567"
        plain = "owner/repo@" + sha
        reusable = "owner/repo/.github/workflows/x.yml@" + sha
        lines = [
            f"      uses: {plain}",
            f"  - uses: {reusable}",
            f"uses: '{plain}'",
            f'uses: "{reusable}"',
            f"      - uses: {plain}  # v1.2.3",
        ]
        for name in ("a.yml", "b.yaml"):
            self.write(name, "\n".join(lines) + "\n")
        self.assertEqual(self.scan(), [])
        self.write("a.yml", f"uses: {plain}  # also other/thing@" + sha + "\n")
        self.only("citation", "a.yml", 1)
        self.write("a.yml", "uses: owner/repo@" + sha[:7] + "\n")
        self.only("citation", "a.yml", 1)
        self.write("a.yml", "uses: owner/repo@" + sha.upper() + "\n")
        self.only("citation", "a.yml", 1)
        self.write("a.yml", f"run: echo {plain}\n")
        self.only("citation", "a.yml", 1)
        self.write("a.yml", "uses: owner/repo@v4\n")
        self.assertEqual(self.scan(), [])
        self.write("a.yml", "ok\n")
        for name in ("a.py", "a.md"):
            self.write(name, f"uses: {plain}\n")
            self.only("citation", name, 1)
            (self.root / name).unlink()

    def test_archive_and_broken_links_apply_to_markdown_only(self):
        self.write("docs/a.md", "[Old](../plans/archive/old.md)\n")
        self.write("plans/archive/old.md", "old\n")
        self.only("archive-link", "docs/a.md", 1)
        self.write("docs/a.md", "ok\n")
        self.write("src/build.py", 'link = "[x](../plans/archive/old.md)"\n')
        self.assertEqual(self.scan(), [])
        self.write("docs/a.md", "line\n[Gone](missing.md)\n")
        self.only("broken-link", "docs/a.md", 2)
        self.write("docs/a.md", "[Out](../../outside.md)\n[Ref][r]\n\n[r]: absent.md\n")
        self.assertEqual([f.line for f in self.scan()], [1, 4])
        self.write("docs/a.md", "[Template](../<slug>.md) and [Other](history/<slug>.md)\n")
        self.assertEqual(self.scan(), [])
        self.write("docs/a.md", "```\n[Gone](missing.md)\n```\n`[Gone](missing.md)`\n[Top](#top)\n")
        self.assertEqual(self.scan(), [])

    def test_links_into_lifecycle_archives_are_not_archive_links(self):
        self.write("specification/plans/archive/done.md", "done\n")
        self.write("docs/a.md", "[Done](../specification/plans/archive/done.md#top)\n")
        self.write("specification/plans/README.md", "[Done](archive/done.md)\n")
        self.assertEqual(self.scan(), [])
        self.write("docs/a.md", "[Gone](../specification/plans/archive/gone.md)\n")
        self.only("broken-link", "docs/a.md", 1)

    def test_request_archive_and_root_absolute_links_are_not_archive_links(self):
        self.write("specification/requests/archive/done.md", "done\n")
        self.write("specification/plans/archive/x.md", "x\n")
        self.write("docs/a.md", "[Request](../specification/requests/archive/done.md)\n")
        self.write("docs/b.md", "[Plan](/specification/plans/archive/x.md)\n")
        self.assertEqual(self.scan(), [])

    def test_other_archive_folders_and_escaping_links_stay_archive_links(self):
        self.write("docs/archive/old.md", "old\n")
        self.write("docs/a.md", "[Old](archive/old.md)\n")
        self.only("archive-link", "docs/a.md", 1)
        self.write("docs/a.md", "[Out](../../../../specification/plans/archive/x.md)\n")
        findings = self.scan()
        self.assertIn(
            ("archive-link", "docs/a.md", 1), [(f.scan, f.path, f.line) for f in findings]
        )

    def test_allowlist_exempts_only_exact_citation_and_archive_entries(self):
        citation = "workflow@" + "0123456789abcdef" * 2 + "01234567"
        self.write("docs/a.md", f"x\n{citation}\n")
        self.write("plans/archive/old.md", "old\n")
        self.write("docs/b.md", "[Old](../plans/archive/old.md)\n")
        self.assertEqual(len(self.scan()), 2)
        entries = [
            {"file": "docs/a.md", "line": 2, "scan": "citation", "reason": "Placeholder."},
            {"file": "docs/b.md", "line": 1, "scan": "archive-link", "reason": "Fixture."},
        ]
        self.write("templates/public-release/scan-allowlist.json", json.dumps({"entries": entries}))
        self.assertEqual(self.scan(), [])
        self.write("docs/a.md", f"x\ny\n{citation}\n")
        self.only("citation", "docs/a.md", 3)

    def test_allowlist_never_exempts_secrets_private_paths_or_broken_links(self):
        self.write("a.md", f"{secret()}\n{FAKE_HOME}/x\n[Gone](missing.md)\n")
        entries = [
            {"file": "a.md", "line": line, "scan": scan, "reason": "Attempt."}
            for line, scan in ((1, "secret"), (2, "private-path"), (3, "broken-link"))
        ]
        self.write("templates/public-release/scan-allowlist.json", json.dumps({"entries": entries}))
        kinds = sorted({f.scan for f in self.scan()})
        self.assertEqual(kinds, ["allowlist", "broken-link", "private-path", "secret"])

    def test_cli_names_file_and_line_and_sets_exit_code(self):
        self.write("a.txt", f"x\n{secret()}\n")
        result = subprocess.run(
            [sys.executable, str(SCANNER), str(self.root)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("a.txt:2: [secret]", result.stderr)
        self.assertNotIn(secret(), result.stderr + result.stdout)
        (self.root / "a.txt").write_text("clean\n", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(SCANNER), str(self.root)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_git_directory_symlinks_and_binary_files_are_skipped(self):
        self.write(".git/config", f"{secret()}\n")
        (self.root / "blob.bin").write_bytes(b"\xff\xfe" + secret().encode())
        (self.root / "link.md").symlink_to("missing.md")
        self.assertEqual(self.scan(), [])

    def git_init(self, directory: Path) -> None:
        subprocess.run(
            ["git", "init", "--quiet", "--template=", str(directory)],
            capture_output=True,
            check=True,
        )

    def ignored_log_layout(self) -> None:
        self.write(".gitignore", "/.agent-workflow/\nnode_modules/\n")
        self.write("tracked.txt", "clean\n")
        self.write(".agent-workflow/verification/run.log", f"cwd {FAKE_HOME}/project\n")
        self.write("node_modules/pkg/index.js", f"// {FAKE_HOME}/cache\n")

    def test_ignored_files_are_not_scanned_in_a_git_work_tree(self):
        self.ignored_log_layout()
        self.git_init(self.root)
        subprocess.run(
            ["git", "-C", str(self.root), "add", "--", ".gitignore", "tracked.txt"],
            capture_output=True,
            check=True,
        )
        self.assertEqual(self.scan(), [])
        self.write("tracked.txt", f"cwd {FAKE_HOME}/project\n")
        self.only("private-path", "tracked.txt", 1)

    def test_ignored_files_are_scanned_when_the_root_is_not_a_git_work_tree(self):
        self.ignored_log_layout()
        findings = [(f.path, f.line, f.scan) for f in self.scan()]
        self.assertEqual(
            findings,
            [
                (".agent-workflow/verification/run.log", 1, "private-path"),
                ("node_modules/pkg/index.js", 1, "private-path"),
            ],
        )

    def test_a_root_below_the_top_of_a_work_tree_is_walked_whole(self):
        self.ignored_log_layout()
        self.git_init(self.root.parent)
        (self.root.parent / ".gitignore").write_text("/root/\n", encoding="utf-8")
        self.assertEqual(len(self.scan()), 2)

    def test_untracked_files_that_are_not_ignored_are_scanned_in_a_git_work_tree(self):
        self.ignored_log_layout()
        self.write("docs/new.md", f"See {FAKE_HOME}/notes\n")
        self.write("docs/link.md", "[Missing](gone.md)\n")
        self.git_init(self.root)
        findings = [(f.path, f.line, f.scan) for f in self.scan()]
        self.assertEqual(
            findings, [("docs/link.md", 1, "broken-link"), ("docs/new.md", 1, "private-path")]
        )


if __name__ == "__main__":
    unittest.main()
