"""Tests for dco_check.py."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dco_check  # noqa: E402
from fixture_repo import Repo, run_script  # noqa: E402

ALICE = ("Alice Dev", "alice@example.com")
MAINT = ("Mona Maint", "mona@example.com")
OTHER_MAINT = ("Omar Maint", "omar@example.com")
MAINTAINERS = "# maintainers\n\nmona-maint mona@example.com mona@work.example.com\nomar-maint omar@example.com\n"


def signed(subject: str, who: tuple[str, str]) -> str:
    return f"{subject}\n\nSigned-off-by: {who[0]} <{who[1]}>"


class DcoTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.addCleanup(self.repo.cleanup)
        self.repo.commit({"README.md": "base\n"}, "base")
        self.base = self.repo.sha()
        self.repo.branch("pr")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def maintainers_file(self, text: str = MAINTAINERS) -> str:
        path = Path(self.tmp.name) / "MAINTAINERS"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def run_dco(self, opener: str, maintainers: str = "-", merges: dict | None = None):
        args = [
            "--base",
            self.base,
            "--head",
            self.repo.sha(),
            "--opener",
            opener,
            "--maintainers",
            maintainers,
        ]
        if merges is not None:
            path = Path(self.tmp.name) / "merges.json"
            path.write_text(json.dumps(merges), encoding="utf-8")
            args += ["--merge-verification", str(path)]
        return run_script("dco_check.py", self.repo, *args)

    def commit(self, message: str, author=ALICE, committer=None, name: str = "f.txt") -> str:
        return self.repo.commit({name: message}, message, author=author, committer=committer)

    def test_matching_trailer_passes(self) -> None:
        self.commit(signed("work", ALICE))
        result = self.run_dco("alice")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("PASS", result.stdout)

    def test_trailer_with_a_different_name_or_email_fails(self) -> None:
        for label, trailer in {
            "name": "Signed-off-by: Alice Other <alice@example.com>",
            "email": "Signed-off-by: Alice Dev <other@example.com>",
        }.items():
            with self.subTest(label):
                self.repo.git("reset", "-q", "--hard", self.base)
                self.commit(f"work\n\n{trailer}")
                self.assertEqual(self.run_dco("alice").returncode, 1)

    def test_trailer_outside_the_final_paragraph_fails(self) -> None:
        self.commit(f"work\n\nSigned-off-by: {ALICE[0]} <{ALICE[1]}>\n\nSee issue 4.")
        self.assertEqual(self.run_dco("alice").returncode, 1)

    def test_missing_trailer_fails(self) -> None:
        self.commit("work without sign-off")
        result = self.run_dco("alice")
        self.assertEqual(result.returncode, 1)
        self.assertIn("RESULT: FAIL", result.stdout)

    def test_listed_opener_with_listed_author_is_exempt(self) -> None:
        self.commit("no trailer", author=MAINT)
        result = self.run_dco("Mona-Maint", self.maintainers_file())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("SKIP", result.stdout)

    def test_listed_opener_with_a_second_listed_email_is_exempt(self) -> None:
        self.commit("no trailer", author=("Mona Maint", "MONA@work.example.com"))
        self.assertEqual(self.run_dco("mona-maint", self.maintainers_file()).returncode, 0)

    def test_listed_opener_with_non_maintainer_author_fails(self) -> None:
        self.commit("no trailer", author=ALICE)
        self.assertEqual(self.run_dco("mona-maint", self.maintainers_file()).returncode, 1)

    def test_unlisted_opener_with_maintainer_author_fails(self) -> None:
        self.commit("no trailer", author=MAINT)
        self.assertEqual(self.run_dco("alice", self.maintainers_file()).returncode, 1)

    def test_listed_opener_with_another_listed_maintainers_email_passes(self) -> None:
        self.commit("no trailer", author=OTHER_MAINT)
        self.assertEqual(self.run_dco("mona-maint", self.maintainers_file()).returncode, 0)

    def test_control_characters_in_the_author_name_cannot_forge_fields(self) -> None:
        for sep in ("\x1f", "\x1e", "\x1f\x1e"):
            with self.subTest(repr(sep)):
                self.repo.git("reset", "-q", "--hard", self.base)
                forged = ("Eve" + sep + MAINT[1] + sep + MAINT[1] + sep, "eve@example.com")
                self.commit("no trailer", author=forged)
                result = self.run_dco("mona-maint", self.maintainers_file())
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertNotIn("SKIP", result.stdout)
                self.assertNotIn("RESULT: PASS", result.stdout)

    def test_missing_maintainers_exempts_no_one(self) -> None:
        self.commit("no trailer", author=MAINT)
        self.assertEqual(self.run_dco("mona-maint", "-").returncode, 1)

    def test_malformed_maintainers_line_is_an_input_error(self) -> None:
        self.commit(signed("work", ALICE))
        for bad in ("justalogin\n", "login  double-space@example.com\n", "login notanemail\n"):
            with self.subTest(bad):
                self.assertEqual(self.run_dco("alice", self.maintainers_file(bad)).returncode, 2)

    def web_flow_merge(self, merge_author=ALICE, committer=("GitHub", "noreply@github.com")) -> str:
        self.commit(signed("feature", ALICE), name="feature.txt")
        self.repo.checkout("main")
        self.repo.branch("side")
        self.commit(signed("side", ALICE), name="side.txt")
        self.repo.checkout("pr")
        return self.repo.merge("side", "Merge branch 'main' into pr", merge_author, committer)

    def test_verified_web_flow_merge_is_skipped(self) -> None:
        sha = self.web_flow_merge()
        merges = {sha: {"verified": True, "committer_email": "noreply@github.com"}}
        result = self.run_dco("alice", merges=merges)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"SKIP {sha[:12]}", result.stdout)

    def test_unverified_other_or_unlisted_merge_is_checked(self) -> None:
        sha = self.web_flow_merge()
        cases = {
            "unverified": {sha: {"verified": False, "committer_email": "noreply@github.com"}},
            "other email": {sha: {"verified": True, "committer_email": "alice@example.com"}},
            "absent": {},
        }
        for label, merges in cases.items():
            with self.subTest(label):
                result = self.run_dco("alice", merges=merges)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(f"FAIL {sha[:12]}", result.stdout)

    def test_merge_committed_by_another_email_is_checked_even_if_verified(self) -> None:
        sha = self.web_flow_merge(committer=ALICE)
        merges = {sha: {"verified": True, "committer_email": "noreply@github.com"}}
        self.assertEqual(self.run_dco("alice", merges=merges).returncode, 1)

    def test_more_than_250_commits_are_all_checked(self) -> None:
        self.repo.bulk_commits(260)
        self.commit("last commit has no sign-off")
        result = self.run_dco("alice")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.count("PASS"), 260)
        self.assertEqual(result.stdout.count("FAIL"), 2)  # the last commit line and RESULT

    def test_missing_objects_and_files_are_input_errors(self) -> None:
        self.commit(signed("work", ALICE))
        self.assertEqual(
            run_script(
                "dco_check.py",
                self.repo,
                "--base",
                "f" * 40,
                "--head",
                self.repo.sha(),
                "--opener",
                "alice",
                "--maintainers",
                "-",
            ).returncode,
            2,
        )
        self.assertEqual(self.run_dco("alice", "/nonexistent/MAINTAINERS").returncode, 2)
        self.assertEqual(
            run_script(
                "dco_check.py",
                self.repo,
                "--base",
                self.base,
                "--head",
                self.repo.sha(),
                "--opener",
                "alice",
                "--maintainers",
                "-",
                "--merge-verification",
                "/nonexistent.json",
            ).returncode,
            2,
        )

    def test_cli_help_and_usage_error(self) -> None:
        self.assertEqual(run_script("dco_check.py", self.repo, "--help").returncode, 0)
        self.assertEqual(run_script("dco_check.py", self.repo).returncode, 2)

    def test_empty_range_passes(self) -> None:
        self.assertEqual(self.run_dco("alice").returncode, 0)


class ParseTest(unittest.TestCase):
    def test_parse_skips_comments_and_blank_lines(self) -> None:
        parsed = dco_check.parse_maintainers(MAINTAINERS)
        self.assertEqual(parsed["mona-maint"], {"mona@example.com", "mona@work.example.com"})

    def test_final_paragraph(self) -> None:
        self.assertEqual(dco_check.final_paragraph("subject\n\nbody\n\nA\nB\n\n"), ["A", "B"])


if __name__ == "__main__":
    unittest.main()
