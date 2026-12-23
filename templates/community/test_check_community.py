import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import check_community

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
CHECKER = HERE / "check_community.py"
ADOPTED = (
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CODE_OF_CONDUCT.md",
    "FORKS.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
)


def run_checker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args], capture_output=True, text=True, timeout=120
    )


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "tree"
        self.root.mkdir()

    def copy_templates(self) -> None:
        for name in check_community.community_files(HERE, adopted=False):
            self.put(name, (HERE / name).read_text(encoding="utf-8"))

    def put(self, name: str, text: str, root: Path | None = None) -> None:
        path = (root or self.root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def edit(self, name: str, old: str, new: str) -> None:
        text = (self.root / name).read_text(encoding="utf-8")
        self.assertIn(old, text)
        self.put(name, text.replace(old, new, 1))

    def check(self, adopted: bool = False) -> subprocess.CompletedProcess:
        return run_checker(str(self.root), *(["--adopted"] if adopted else []))

    def assert_fails(self, result: subprocess.CompletedProcess, fragment: str) -> None:
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(
            any(
                line.startswith("FAIL") and fragment in line for line in result.stdout.splitlines()
            ),
            result.stdout,
        )
        self.assertIn("RESULT: FAIL", result.stdout)


class CliTests(Fixture):
    def test_help_exits_zero_with_usage(self):
        result = run_checker("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("usage:", result.stdout)

    def test_valid_template_root_passes(self):
        self.copy_templates()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(result.stdout.rstrip().endswith("RESULT: PASS"))
        self.assertEqual(result.stdout.count("RESULT:"), 1)

    def test_missing_root_exits_two(self):
        self.assertEqual(run_checker(str(self.tmp / "absent")).returncode, 2)

    def test_unknown_option_exits_two(self):
        self.assertEqual(run_checker(str(self.root), "--bogus").returncode, 2)

    def test_missing_template_file_fails(self):
        self.copy_templates()
        (self.root / "FORKS.md").unlink()
        self.assert_fails(self.check(), "FORKS.md: present")


class RunnerTests(Fixture):
    def test_runner_fails_when_no_tests_are_collected(self):
        shutil.copyfile(HERE / "run_community_tests.py", self.tmp / "run_community_tests.py")
        result = subprocess.run(
            [sys.executable, str(self.tmp / "run_community_tests.py")],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("0 tests", result.stdout)


class RealTreeTests(unittest.TestCase):
    def test_templates_and_adopted_hub_pass(self):
        templates = run_checker(str(HERE))
        self.assertEqual(templates.returncode, 0, templates.stdout)
        adopted = run_checker(str(REPO), "--adopted")
        self.assertEqual(adopted.returncode, 0, adopted.stdout)

    def test_adopted_hub_files_exist(self):
        for name in ADOPTED:
            self.assertTrue((REPO / name).is_file(), name)

    def test_adopted_contributing_content(self):
        text = (REPO / "CONTRIBUTING.md").read_text(encoding="utf-8")
        for needle in (
            "submission terms in Section 5",
            "additionally certifies that you have the right to submit",
            "Signed-off-by: <author name> <<author email>>",
            "Agents never add the trailer",
            "listed maintainer",
            "`accepted` issue",
            "failing regression test",
            "AI assistance is allowed",
        ):
            self.assertIn(needle, text)
        self.assertNotIn("AI_POLICY", text)

    def test_forks_and_profile_content(self):
        forks = (HERE / "FORKS.md").read_text(encoding="utf-8")
        for needle in (
            "Forks are welcome",
            "Section 6",
            "renames itself",
            "private vulnerability reporting",
            "accepted",
        ):
            self.assertIn(needle, forks)
        profile = (HERE / "org-defaults/profile/README.md").read_text(encoding="utf-8")
        for needle in (
            "{{REPOSITORY_TABLE}}",
            "SECURITY.md",
            "CODE_OF_CONDUCT.md",
            "machine-learning",
        ):
            self.assertIn(needle, profile)

    def test_no_stand_in_licence_in_templates(self):
        self.assertFalse((HERE / "LICENSE").exists())


class RuleTests(Fixture):
    def setUp(self):
        super().setUp()
        self.copy_templates()

    def test_rule1_undefined_label(self):
        self.edit(".github/ISSUE_TEMPLATE/bug.yml", "  - needs-triage", "  - nonsense")
        self.assert_fails(self.check(), "bug.yml: labels are intake labels")

    def test_rule1_missing_body(self):
        self.edit(".github/ISSUE_TEMPLATE/feature.yml", "body:", "bodies:")
        self.assert_fails(self.check(), "feature.yml: top-level body")

    def test_rule1_inline_labels_subset(self):
        self.edit(
            ".github/ISSUE_TEMPLATE/bug.yml",
            "labels:\n  - needs-triage",
            "labels: [needs-triage, accepted]",
        )
        self.assertEqual(self.check().returncode, 0)

    def test_rule2_blank_issues_enabled(self):
        self.edit(
            ".github/ISSUE_TEMPLATE/config.yml",
            "blank_issues_enabled: false",
            "blank_issues_enabled: true",
        )
        self.assert_fails(self.check(), "config.yml: blank_issues_enabled")

    def test_rule2_contact_link_without_discussions(self):
        self.edit(".github/ISSUE_TEMPLATE/config.yml", "/discussions", "/elsewhere")
        self.assert_fails(self.check(), "config.yml: contact_links")

    def test_rule3_missing_check_key(self):
        self.edit(
            ".github/PULL_REQUEST_TEMPLATE.md", "Check: {{CHECK_NAME}}", "Chk: {{CHECK_NAME}}"
        )
        self.assert_fails(self.check(), "evidence key Check:")

    def test_rule3_missing_not_run(self):
        self.edit(".github/PULL_REQUEST_TEMPLATE.md", "NOT RUN: <reason>", "skipped")
        self.assert_fails(self.check(), "NOT RUN: <reason>")

    def test_rule4_wrong_conduct_contact(self):
        for name in ("CODE_OF_CONDUCT.md", "org-defaults/CODE_OF_CONDUCT.md"):
            self.edit(name, check_community.CONDUCT_CONTACT, "someone@example.com")
        result = self.check()
        self.assert_fails(result, "CODE_OF_CONDUCT.md: contains bets_article.5p@icloud.com")
        self.assertIn("FAIL org-defaults/CODE_OF_CONDUCT.md", result.stdout)

    def test_rule4_security_needs_table(self):
        self.edit("SECURITY.md", "| Version", "| Release")
        self.assert_fails(self.check(), "SECURITY.md: supported-versions table")

    def test_rule4_security_needs_reporting(self):
        self.edit("org-defaults/SECURITY.md", "private vulnerability reporting", "email")
        self.assert_fails(self.check(), "org-defaults/SECURITY.md: names private")

    def test_rule5_contributing_missing_term(self):
        self.edit("CONTRIBUTING.md", "git rebase --signoff", "git rebase")
        self.assert_fails(self.check(), "CONTRIBUTING.md: contains git rebase --signoff")

    def test_rule6_lowercase_placeholder_in_template(self):
        self.edit("FORKS.md", "{{REPOSITORY_NAME}}", "{{repository_name}}")
        self.assert_fails(self.check(), "FORKS.md: placeholders")

    def test_rule6_leftover_placeholder_when_adopted(self):
        self.assert_fails(self.check(adopted=True), "no placeholders")

    def test_rule7_home_directory_path(self):
        self.edit("FORKS.md", "# Forks", f"# Forks\n\nSee {Path.home() / 'notes'}.")
        self.assert_fails(self.check(), "[private-path]")

    def test_rule7_template_link_outside_set(self):
        self.edit("FORKS.md", "# Forks", "# Forks\n\nSee [the licence](LICENSE).")
        self.assert_fails(self.check(), "leaves the community set")

    def test_rule7_https_link_outside_set_passes(self):
        self.edit(
            "FORKS.md", "# Forks", "# Forks\n\nSee [the licence](https://example.com/LICENSE)."
        )
        self.assertEqual(self.check().returncode, 0)

    def test_filled_adopted_tree_passes_and_only_present_files_are_checked(self):
        self.assertEqual(run_checker(str(self.tmp / "tree"), "--adopted").returncode, 1)
        empty = self.tmp / "adopted"
        empty.mkdir()
        self.put("FORKS.md", "# Forks\n\nPlain text.\n", empty)
        result = run_checker(str(empty), "--adopted")
        self.assertEqual(result.returncode, 0, result.stdout)


class AdoptedLinkTests(Fixture):
    def adopted_file(self, text: str) -> None:
        self.put("FORKS.md", text)

    def test_links_to_existing_outside_targets_pass_through_stand_ins(self):
        self.put("AGENTS.md", "[x](nowhere-else.md)\n")
        self.put("docs/WORKFLOW.md", "[y](missing.md)\n")
        self.adopted_file(
            "See [agents](AGENTS.md#git-workflow) and [workflow](docs/WORKFLOW.md) and [docs](docs/).\n"
        )
        result = self.check(adopted=True)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_link_to_missing_target_fails(self):
        self.adopted_file("See [gone](docs/GONE.md).\n")
        self.assert_fails(self.check(adopted=True), "[broken-link]")


class ScannerErrorTests(Fixture):
    def setUp(self):
        super().setUp()
        self.put("FORKS.md", "# Forks\n")
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()

    def fake(self, body: str) -> Path:
        path = self.tmp / "fake_scanner.py"
        path.write_text(body, encoding="utf-8")
        return path

    def run_scan(self, scanner: Path, timeout: float = 5) -> tuple[list[str], bool]:
        lines = []
        report = check_community.Report()
        original = tempfile.tempdir
        tempfile.tempdir = str(self.scratch)
        try:
            import contextlib
            import io

            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                check_community.run_scan(
                    report, self.root, ["FORKS.md"], adopted=True, scanner=scanner, timeout=timeout
                )
            lines = buffer.getvalue().splitlines()
        finally:
            tempfile.tempdir = original
        return lines, report.failed

    def assert_scanner_error(self, scanner: Path, timeout: float = 5) -> None:
        lines, failed = self.run_scan(scanner, timeout)
        self.assertTrue(failed)
        self.assertTrue(any(l.startswith("FAIL scan: scanner error") for l in lines), lines)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_exit_two(self):
        self.assert_scanner_error(self.fake("import sys\nsys.exit(2)\n"))

    def test_crash(self):
        self.assert_scanner_error(self.fake("raise RuntimeError('boom')\n"))

    def test_timeout(self):
        self.assert_scanner_error(self.fake("import time\ntime.sleep(30)\n"), timeout=1)

    def test_clean_run_leaves_no_directory(self):
        lines, failed = self.run_scan(self.fake("import sys\nsys.exit(0)\n"))
        self.assertFalse(failed)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_real_scanner_path_is_the_release_scanner(self):
        self.assertEqual(check_community.SCANNER, REPO / "templates/public-release/scan_root.py")
        self.assertTrue(check_community.SCANNER.is_file())


if __name__ == "__main__":
    unittest.main()
