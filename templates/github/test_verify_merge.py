"""Tests for evidence.py and verify_merge.py using replayable temporary Git fixtures."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import evidence  # noqa: E402
import verify_merge  # noqa: E402
from fixture_repo import ENV_BASE, Repo, run_script  # noqa: E402

import os  # noqa: E402
import subprocess  # noqa: E402

MONA = ("Mona Maint", "mona@example.com")
ALICE = ("Alice Dev", "alice@example.com")
PLAN_PATH = "specification/plans/demo.md"
PLAN_HASH = "sha256:" + "ab" * 32
URL = "https://example.test/run/1"

PLAN = f"""# Demo plan

**Status:** ready | **Updated:** 2026-01-01T00:00:00Z
**Verified hash:** {PLAN_HASH}

## Goal

Goal text.

## Scope

**In scope**

- Things.

**Must not touch:** `locked/`

## Implementation tasks

### T1 — First

- **Depends on:** None
- **Likely files:** `src/`
- **Must not touch:** `src/private/`
- **Implementation:** do it.
- **Acceptance criteria:**
  - [ ] done
- **Verification:** `bun run verify`
- **Progress:** [ ] Not started

## Review fixes

None.
"""

BASE_FILES = {
    "README.md": "base\n",
    ".github/pr-evidence.json": json.dumps(
        {"version": 1, "required_checks": ["verify"], "optional_checks": ["lint"]}
    ),
    ".github/MAINTAINERS": "mona mona@example.com\n",
    ".github/CODEOWNERS": "/protected/ @mona\n",
}


def evidence_text(base: str, head: str, **over) -> str:
    """Build a valid evidence paragraph; keyword overrides replace single lines or lists."""
    values = {
        "PR-Evidence": ["v1"],
        "Repository": ["o/r"],
        "Pull-Request": ["7"],
        "Issue": ["none"],
        "Plan": ["none"],
        "Base": [base],
        "Head": [head],
        "Governance-Pin": ["not yet adopted"],
        "Review": [f"Claude Code (claude-opus-5-5) at {head}"],
        "Code-Owner-Review": ["not required"],
        "Check": [f"verify PASS {URL}", "lint NOT RUN: no linter yet"],
    }
    for key, value in over.items():
        values[key.replace("_", "-")] = value if isinstance(value, list) else [value]
    lines = []
    for key in values:
        lines += [f"{key}: {v}" for v in values[key]]
    return "\n".join(lines)


class Scenario(unittest.TestCase):
    """A main branch, a feature branch and a no-ff merge carrying evidence."""

    def setUp(self) -> None:
        self.repo = Repo()
        self.addCleanup(self.repo.cleanup)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def build(self, base_files=None, feature=None, **over) -> str:
        r = self.repo
        r.commit(base_files if base_files is not None else BASE_FILES, "base")
        self.base = r.sha()
        r.branch("feature")
        for files, message in feature or [({"src/a.txt": "a\n"}, "feature work")]:
            r.commit(files, message, author=ALICE)
        self.head = r.sha()
        r.checkout("main")
        text = evidence_text(self.base, self.head, **over)
        self.evidence = text
        self.merge_sha = r.merge("feature", f"Merge pull request #7 from a/feature\n\n{text}", MONA)
        return self.merge_sha

    def verify(self, *args: str, cwd=None):
        return run_script("verify_merge.py", cwd or self.repo, *args)

    def merge_result(self, **kw):
        return self.verify("merge", self.merge_sha, *kw.get("extra", []))

    def assertFails(self, result, check: str) -> None:
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout, rf"(?m)^FAIL {re.escape(check)}:")


class GrammarTest(unittest.TestCase):
    def parse(self, **over):
        return evidence.parse(evidence_text("a" * 40, "b" * 40, **over))

    def test_valid_evidence_parses(self) -> None:
        ev = self.parse()
        self.assertEqual(ev.pull_request, 7)
        self.assertEqual([c.status for c in ev.checks], ["PASS", "NOT RUN"])
        self.assertIsNone(ev.governance_pin)

    def test_check_names_with_spaces_and_slashes(self) -> None:
        ev = self.parse(
            Check=[
                f"hub / static-checks-unicode PASS {URL}",
                f"build / unit tests FAIL {URL}",
                "lint / style NOT RUN: waiting on runner",
                "odd NOT RUN: name NOT RUN: reason",
            ]
        )
        self.assertEqual(
            [(c.name, c.status, c.detail) for c in ev.checks],
            [
                ("hub / static-checks-unicode", "PASS", URL),
                ("build / unit tests", "FAIL", URL),
                ("lint / style", "NOT RUN", "waiting on runner"),
                ("odd", "NOT RUN", "name NOT RUN: reason"),
            ],
        )

    def test_invalid_grammar_is_rejected(self) -> None:
        cases = {
            "not run without reason": {"Check": ["lint NOT RUN: "]},
            "bad status": {"Check": [f"verify MAYBE {URL}"]},
            "at-prefixed login": {"Code_Owner_Review": "approved by @mona"},
            "bypass without reason": {"Code_Owner_Review": "bypassed by mona"},
            "short base": {"Base": "abc"},
            "bad pin": {"Governance_Pin": "main"},
            "bad review": {"Review": ["Claude Code at " + "b" * 40]},
            "bad plan": {"Plan": "specification/plans/demo.md nohash"},
            "bad version": {"PR_Evidence": "v2"},
        }
        for label, over in cases.items():
            with self.subTest(label), self.assertRaises(evidence.EvidenceError):
                self.parse(**over)

    def test_key_order_and_missing_rows_are_rejected(self) -> None:
        text = evidence_text("a" * 40, "b" * 40)
        lines = text.split("\n")
        with self.assertRaises(evidence.EvidenceError):
            evidence.parse("\n".join([lines[1], lines[0], *lines[2:]]))
        with self.assertRaises(evidence.EvidenceError):
            evidence.parse("\n".join(l for l in lines if not l.startswith("Check:")))
        with self.assertRaises(evidence.EvidenceError):
            evidence.parse("\n".join(l for l in lines if not l.startswith("Review:")))
        with self.assertRaises(evidence.EvidenceError):
            evidence.parse("subject only")

    def test_only_the_final_paragraph_is_evidence(self) -> None:
        text = "Merge pull request #7\n\nbody text\n\n" + evidence_text("a" * 40, "b" * 40)
        self.assertEqual(evidence.parse(text).head, "b" * 40)


class CodeOwnersTest(unittest.TestCase):
    def owned(self, text: str, path: str) -> bool:
        return verify_merge.code_owned(path, verify_merge.parse_codeowners(text))

    def test_leading_slash_anchors_and_bare_patterns_match_at_any_depth(self) -> None:
        self.assertTrue(self.owned("/docs/ @a", "docs/x.md"))
        self.assertFalse(self.owned("/docs/ @a", "sub/docs/x.md"))
        self.assertTrue(self.owned("docs/ @a", "sub/docs/x.md"))
        self.assertTrue(self.owned("test_*.py @a", "deep/er/test_x.py"))
        self.assertFalse(self.owned("/test_*.py @a", "deep/test_x.py"))
        self.assertTrue(self.owned("/AGENTS.md @a", "AGENTS.md"))
        self.assertFalse(self.owned("/AGENTS.md @a", "sub/AGENTS.md"))

    def test_a_pattern_with_an_inner_slash_is_anchored(self) -> None:
        self.assertTrue(self.owned("src/gen @a", "src/gen/x.py"))
        self.assertFalse(self.owned("src/gen @a", "lib/src/gen/x.py"))

    def test_trailing_slash_matches_a_directory_only(self) -> None:
        self.assertTrue(self.owned("build/ @a", "build/out.txt"))
        self.assertFalse(self.owned("build/ @a", "build"))
        self.assertFalse(self.owned("build/ @a", "rebuild/x"))

    def test_star_excludes_slash_and_double_star_crosses_it(self) -> None:
        self.assertTrue(self.owned("/src/*.py @a", "src/x.py"))
        self.assertFalse(self.owned("/src/*.py @a", "src/sub/x.py"))
        self.assertTrue(self.owned("/src/**/x.py @a", "src/sub/deep/x.py"))
        self.assertTrue(self.owned("/src/**/x.py @a", "src/x.py"))
        self.assertTrue(self.owned("**/logs @a", "a/b/logs/x"))
        self.assertTrue(self.owned("/src/** @a", "src/a/b.txt"))
        self.assertTrue(self.owned("*.test.* @a", "x/foo.test.ts"))

    def test_last_match_wins_and_an_ownerless_line_unowns(self) -> None:
        text = "/docs/ @a\n/docs/public/\n"
        self.assertTrue(self.owned(text, "docs/private.md"))
        self.assertFalse(self.owned(text, "docs/public/readme.md"))
        self.assertTrue(self.owned("* @a\n/docs/ @b\n", "docs/x"))
        self.assertFalse(self.owned("# comment\n\n", "docs/x"))


class MergeVerificationTest(Scenario):
    def test_valid_merge_passes_in_a_fresh_clone_after_the_branch_is_deleted(self) -> None:
        self.build()
        origin = Path(self.tmp.name) / "origin.git"
        env = {**os.environ, **ENV_BASE}
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True, env=env
        )
        self.repo.git(
            "push", "-q", str(origin), "main"
        )  # fixture-local bare origin, never a real remote
        self.repo.git("branch", "-D", "feature")
        clone = Path(self.tmp.name) / "clone"
        subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, env=env)
        for args in (["merge", self.merge_sha], ["history", "--since", self.base]):
            with self.subTest(args[0]):
                result = self.verify(*args, cwd=clone)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("RESULT: PASS", result.stdout)

    def test_candidate_passes_before_merge(self) -> None:
        r = self.repo
        r.commit(BASE_FILES, "base")
        base = r.sha()
        r.branch("feature")
        r.commit({"src/a.txt": "a\n"}, "work", author=ALICE)
        head = r.sha()
        file = Path(self.tmp.name) / "evidence.txt"
        file.write_text(evidence_text(base, head) + "\n", encoding="utf-8")
        ok = self.verify("candidate", "--base", base, "--head", head, "--evidence", str(file))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        other = self.verify("candidate", "--base", head, "--head", head, "--evidence", str(file))
        self.assertFails(other, "base-head")

    def test_wrong_parents_fail(self) -> None:
        self.build(Base="c" * 40)
        self.assertFails(self.merge_result(), "base-head")

    def test_wrong_head_fails(self) -> None:
        self.build(Head="d" * 40, Review=f"Claude Code (m) at {'d' * 40}")
        self.assertFails(self.merge_result(), "base-head")

    def test_stale_review_fails(self) -> None:
        self.build(Review=f"Claude Code (claude-opus-5-5) at {'e' * 40}")
        self.assertFails(self.merge_result(), "review")

    def test_merge_not_on_first_parent_history_fails(self) -> None:
        self.build()
        self.repo.git("branch", "elsewhere", self.base)
        result = self.verify("merge", self.merge_sha, "--ref", "elsewhere")
        self.assertFails(result, "first-parent")

    def test_merge_tree_differing_from_head_fails(self) -> None:
        r = self.repo
        r.commit(BASE_FILES, "base")
        base = r.sha()
        r.branch("feature")
        r.commit({"src/a.txt": "a\n"}, "work", author=ALICE)
        head = r.sha()
        r.checkout("main")
        text = evidence_text(base, head)
        r.git("merge", "-q", "--no-ff", "--no-commit", "feature", env=r.env(MONA))
        r.write("extra.txt", "sneaked in\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", f"Merge\n\n{text}", env=r.env(MONA))
        self.merge_sha = r.sha()
        self.assertFails(self.verify("merge", self.merge_sha), "merge-tree")

    def test_base_not_an_ancestor_of_head_fails(self) -> None:
        r = self.repo
        r.commit(BASE_FILES, "base")
        r.branch("feature")
        r.commit({"src/a.txt": "a\n"}, "work", author=ALICE)
        head = r.sha()
        r.checkout("main")
        r.commit({"later.txt": "x\n"}, "main moves on")
        base = r.sha()
        file = Path(self.tmp.name) / "e.txt"
        file.write_text(evidence_text(base, head), encoding="utf-8")
        result = self.verify("candidate", "--base", base, "--head", head, "--evidence", str(file))
        self.assertFails(result, "up-to-date")

    def test_required_check_states_fail(self) -> None:
        cases = {
            "fail": [f"verify FAIL {URL}"],
            "not run": ["verify NOT RUN: skipped"],
            "missing": ["lint NOT RUN: x"],
            "duplicate": [f"verify PASS {URL}", f"verify PASS {URL}"],
            "unlisted": [f"verify PASS {URL}", f"extra PASS {URL}"],
            "optional fail": [f"verify PASS {URL}", f"lint FAIL {URL}"],
        }
        for label, rows in cases.items():
            with self.subTest(label):
                self.repo = Repo()
                self.addCleanup(self.repo.cleanup)
                self.build(Check=rows)
                self.assertFails(self.merge_result(), "required-checks")

    def test_optional_check_not_run_with_a_reason_passes(self) -> None:
        self.build(Check=[f"verify PASS {URL}", "lint NOT RUN: runner unavailable"])
        self.assertEqual(self.merge_result().returncode, 0)

    def test_pr_evidence_json_missing_or_malformed_at_base_fails(self) -> None:
        for label, files in {
            "missing": {k: v for k, v in BASE_FILES.items() if k != ".github/pr-evidence.json"},
            "malformed": {**BASE_FILES, ".github/pr-evidence.json": "{not json"},
            "wrong shape": {**BASE_FILES, ".github/pr-evidence.json": '{"version": 1}'},
        }.items():
            with self.subTest(label):
                self.repo = Repo()
                self.addCleanup(self.repo.cleanup)
                self.build(base_files=files)
                self.assertFails(self.merge_result(), "required-checks")

    def test_pr_cannot_drop_a_required_row_by_editing_the_list(self) -> None:
        self.build(
            feature=[
                (
                    {
                        ".github/pr-evidence.json": json.dumps(
                            {"version": 1, "required_checks": [], "optional_checks": ["verify"]}
                        )
                    },
                    "weaken list",
                )
            ],
            Check=["lint NOT RUN: x"],
        )
        self.assertFails(self.merge_result(), "required-checks")

    def test_governance_pin(self) -> None:
        pin = "9" * 40
        lock = {"governance.lock.json": json.dumps({"commit": pin})}
        for label, over, ok in (
            ("match", {"Governance_Pin": pin}, True),
            ("mismatch", {"Governance_Pin": "8" * 40}, False),
            ("not adopted while lock exists", {}, False),
        ):
            with self.subTest(label):
                self.repo = Repo()
                self.addCleanup(self.repo.cleanup)
                self.build(feature=[({"src/a.txt": "a\n", **lock}, "add lock")], **over)
                result = self.merge_result()
                self.assertEqual(result.returncode, 0 if ok else 1, result.stdout)
                if not ok:
                    self.assertFails(result, "governance-pin")

    def test_pin_without_a_lock_fails_and_no_lock_passes(self) -> None:
        self.build()
        self.assertEqual(self.merge_result().returncode, 0)
        self.repo = Repo()
        self.addCleanup(self.repo.cleanup)
        self.build(Governance_Pin="7" * 40)
        self.assertFails(self.merge_result(), "governance-pin")

    def test_code_owner_review_rules(self) -> None:
        cases = {
            "approved by listed": ({"Code_Owner_Review": "approved by mona"}, 0),
            "bypassed by listed": ({"Code_Owner_Review": "bypassed by Mona: urgent fix"}, 0),
            "unlisted approver": ({"Code_Owner_Review": "approved by mallory"}, 1),
            "unlisted bypass": ({"Code_Owner_Review": "bypassed by mallory: nope"}, 1),
        }
        for label, (over, code) in cases.items():
            with self.subTest(label):
                self.repo = Repo()
                self.addCleanup(self.repo.cleanup)
                self.build(**over)
                self.assertEqual(self.merge_result().returncode, code)

    def test_approver_without_maintainers_at_base_fails(self) -> None:
        files = {k: v for k, v in BASE_FILES.items() if k != ".github/MAINTAINERS"}
        for text in ("approved by mona", "bypassed by mona: reason"):
            with self.subTest(text):
                self.repo = Repo()
                self.addCleanup(self.repo.cleanup)
                self.build(base_files=files, Code_Owner_Review=text)
                self.assertFails(self.merge_result(), "code-owner-review")

    def test_not_required_fails_when_a_code_owned_path_changed(self) -> None:
        self.build(feature=[({"protected/x.txt": "x\n"}, "touch protected")])
        self.assertFails(self.merge_result(), "code-owner-review")

    def test_not_required_passes_with_no_codeowners_file(self) -> None:
        files = {k: v for k, v in BASE_FILES.items() if k != ".github/CODEOWNERS"}
        self.build(base_files=files, feature=[({"protected/x.txt": "x\n"}, "work")])
        self.assertEqual(self.merge_result().returncode, 0)

    def test_codeowners_file_comes_from_base_not_head(self) -> None:
        self.build(
            feature=[
                (
                    {".github/CODEOWNERS": "# nothing is owned now\n", "protected/x.txt": "x\n"},
                    "edit owners",
                )
            ]
        )
        self.assertFails(self.merge_result(), "code-owner-review")

    def test_unknown_objects_and_unreadable_files_exit_two(self) -> None:
        self.build()
        self.assertEqual(self.verify("merge", "f" * 40).returncode, 2)
        self.assertEqual(self.verify("merge", self.merge_sha, "--ref", "nope").returncode, 2)
        self.assertEqual(self.verify("history", "--since", "f" * 40).returncode, 2)
        result = self.verify(
            "candidate", "--base", self.base, "--head", self.head, "--evidence", "/nonexistent"
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.verify("bogus").returncode, 2)
        self.assertEqual(self.verify().returncode, 2)

    def test_cli_help_and_output_shape(self) -> None:
        self.build()
        self.assertEqual(self.verify("--help").returncode, 0)
        out = self.merge_result().stdout.strip().splitlines()
        self.assertTrue(
            all(re.match(r"^(PASS|FAIL|WARN) [a-z-]+: ", l) or l.startswith("RESULT:") for l in out)
        )
        self.assertEqual(out[-1], "RESULT: PASS")

    def test_malformed_evidence_fails(self) -> None:
        self.build(Check=["lint NOT RUN: "])
        self.assertFails(self.merge_result(), "evidence")

    def test_non_merge_commit_fails(self) -> None:
        self.build()
        self.assertFails(self.verify("merge", self.base), "merge-shape")


class HistoryTest(Scenario):
    def test_direct_push_and_rewritten_history_fail(self) -> None:
        self.build()
        self.repo.commit({"direct.txt": "pushed straight to main\n"}, "direct push")
        result = self.verify("history", "--since", self.base)
        self.assertFails(result, "history")
        self.assertIn("direct push", result.stdout)

    def test_activation_commit_must_be_on_first_parent_history(self) -> None:
        self.build()
        result = self.verify("history", "--since", self.head)
        self.assertFails(result, "activation")

    def test_failing_merge_in_history_is_reported(self) -> None:
        self.build(Review=f"Claude Code (m) at {'e' * 40}")
        self.assertFails(self.verify("history", "--since", self.base), "review")


class PlanChecksTest(Scenario):
    def plan_build(self, feature, base_files=None, **over):
        files = {**BASE_FILES, PLAN_PATH: PLAN, **(base_files or {})}
        over.setdefault("Plan", f"{PLAN_PATH} {PLAN_HASH}")
        return self.build(base_files=files, feature=feature, **over)

    def test_valid_task_commit_passes(self) -> None:
        self.plan_build([({"src/a.txt": "a\n"}, "demo T1: add a")])
        result = self.merge_result()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_plan_hash_mismatch_fails(self) -> None:
        self.plan_build(
            [({"src/a.txt": "a\n"}, "demo T1: add a")], Plan=f"{PLAN_PATH} sha256:{'0' * 64}"
        )
        self.assertFails(self.merge_result(), "plan")

    def test_wrong_subject_fails(self) -> None:
        self.plan_build([({"src/a.txt": "a\n"}, "add a without a task id")])
        self.assertFails(self.merge_result(), "subject")

    def test_unknown_task_id_fails(self) -> None:
        self.plan_build([({"src/a.txt": "a\n"}, "demo T9: nothing")])
        self.assertFails(self.merge_result(), "scope")

    def test_task_and_plan_wide_must_not_touch_fail(self) -> None:
        for path in ("src/private/key.txt", "locked/x.txt"):
            with self.subTest(path):
                self.repo = Repo()
                self.addCleanup(self.repo.cleanup)
                self.plan_build([({path: "x\n"}, "demo T1: touch denied path")])
                self.assertFails(self.merge_result(), "scope")

    def test_path_outside_likely_files_warns_without_failing(self) -> None:
        self.plan_build(
            [
                (
                    {"other/file.txt": "x\n", "specification/plans/README.md": "index\n"},
                    "demo T1: extra file",
                )
            ]
        )
        result = self.merge_result()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("WARN scope: other/file.txt outside Likely files", result.stdout)
        self.assertNotIn("README.md outside", result.stdout)

    def test_clean_update_merge_passes_without_subject_or_scope_check(self) -> None:
        r = self.repo
        r.commit({**BASE_FILES, PLAN_PATH: PLAN}, "base")
        r.branch("feature")
        r.commit({"src/a.txt": "a\n"}, "demo T1: add a", author=ALICE)
        r.checkout("main")
        r.commit({"locked/main-change.txt": "x\n"}, "main moves on (touches a denied path)")
        base = r.sha()
        r.checkout("feature")
        r.merge("main", "Merge branch 'main' into feature", ALICE)
        head = r.sha()
        r.checkout("main")
        text = evidence_text(base, head, Plan=f"{PLAN_PATH} {PLAN_HASH}")
        self.merge_sha = r.merge("feature", f"Merge pull request #7\n\n{text}", MONA)
        self.base, self.head = base, head
        result = self.merge_result()
        self.assertEqual(result.returncode, 0, result.stdout)

    INDEX = (
        "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"
    )

    def index_conflict_candidate(self, tweak=None, extra=None):
        """A feature branch whose merge with main conflicts only on the plan index."""
        row = "| [demo](demo.md) | ready | A (M) | R (M) | {} |\n"
        index_path = "specification/plans/README.md"
        r = self.repo
        r.commit(
            {**BASE_FILES, PLAN_PATH: PLAN, index_path: self.INDEX + row.format("demo")}, "base"
        )
        r.branch("feature")
        r.commit(
            {"src/a.txt": "a\n", index_path: self.INDEX + row.format("demo v2")},
            "demo T1: edit",
            author=ALICE,
        )
        r.checkout("main")
        other = "| [other](other.md) | draft | A (M) | — | other |\n"
        r.commit({index_path: self.INDEX + row.format("demo") + other}, "main adds a row")
        base = r.sha()
        r.checkout("feature")
        r.git("merge", "-q", "--no-ff", "--no-commit", "main", env=r.env(ALICE), check=False)
        self.assertEqual(r.git("diff", "--name-only", "--diff-filter=U"), index_path)
        verify_merge.load_plan_modules()  # puts plan_index on sys.path
        import plan_index

        text = plan_index.reconcile(
            self.INDEX + row.format("demo") + other,
            self.INDEX + row.format("demo v2"),
            self.INDEX + row.format("demo"),
            PLAN_PATH,
        )
        r.write(index_path, tweak(text) if tweak else text)
        for name, content in (extra or {}).items():
            r.write(name, content)
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "Merge main into feature", env=r.env(ALICE))
        head = r.sha()
        file = Path(self.tmp.name) / "evidence.txt"
        file.write_text(
            evidence_text(base, head, Plan=f"{PLAN_PATH} {PLAN_HASH}") + "\n", encoding="utf-8"
        )
        return self.verify("candidate", "--base", base, "--head", head, "--evidence", str(file))

    def test_index_only_conflict_merge_passes_when_reconciled(self) -> None:
        result = self.index_conflict_candidate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("reconciles specification/plans/README.md", result.stdout)

    def test_index_conflict_merge_fails_on_one_byte_or_another_path(self) -> None:
        self.assertFails(self.index_conflict_candidate(tweak=lambda t: t + " "), "update-merge")

    def test_index_conflict_merge_fails_when_it_changes_another_path(self) -> None:
        result = self.index_conflict_candidate(extra={"src/b.txt": "b\n"})
        self.assertFails(result, "update-merge")

    def test_merge_with_unreachable_second_parent_fails(self) -> None:
        r = self.repo
        r.commit({**BASE_FILES, PLAN_PATH: PLAN}, "base")
        base = r.sha()
        r.branch("side")
        r.commit({"side.txt": "s\n"}, "side work, never on main", author=ALICE)
        r.checkout("main")
        r.branch("feature")
        r.commit({"src/a.txt": "a\n"}, "demo T1: add a", author=ALICE)
        r.merge("side", "Merge side", ALICE)
        head = r.sha()
        r.checkout("main")
        text = evidence_text(base, head, Plan=f"{PLAN_PATH} {PLAN_HASH}")
        self.merge_sha = r.merge("feature", f"Merge pull request #7\n\n{text}", MONA)
        self.assertFails(self.merge_result(), "update-merge")

    def test_merge_with_conflict_resolution_fails(self) -> None:
        r = self.repo
        r.commit({**BASE_FILES, PLAN_PATH: PLAN, "f.txt": "one\n"}, "base")
        r.branch("feature")
        r.commit({"f.txt": "feature\n"}, "demo T1: edit f", author=ALICE)
        r.checkout("main")
        r.commit({"f.txt": "main\n"}, "main edits f")
        base = r.sha()
        r.checkout("feature")
        r.git("merge", "-q", "--no-ff", "--no-commit", "main", env=r.env(ALICE), check=False)
        r.write("f.txt", "resolved\n")
        r.git("add", "-A")
        r.git("commit", "-q", "-m", "Merge main with a resolution", env=r.env(ALICE))
        head = r.sha()
        r.checkout("main")
        text = evidence_text(base, head, Plan=f"{PLAN_PATH} {PLAN_HASH}")
        self.merge_sha = r.merge("feature", f"Merge pull request #7\n\n{text}", MONA)
        self.assertFails(self.merge_result(), "update-merge")

    def test_plan_none_runs_no_subject_or_scope_check(self) -> None:
        self.build(feature=[({"locked/x.txt": "x\n"}, "no grammar at all")])
        self.assertEqual(self.merge_result().returncode, 0)

    def test_global_skill_modules_are_loaded_unchanged_by_path(self) -> None:
        modules = verify_merge.load_plan_modules()
        self.assertTrue(modules["fix_provenance"].subject_pattern("demo").match("demo T1: x"))
        self.assertEqual(modules["plan_structure"].scope_rules(PLAN, "T1")[0], ["src/"])


class GitVersionTest(unittest.TestCase):
    def test_old_git_is_an_input_error(self) -> None:
        original = verify_merge.git_text
        verify_merge.git_text = lambda *a: "git version 2.37.9"
        self.addCleanup(setattr, verify_merge, "git_text", original)
        with self.assertRaises(verify_merge.InputError):
            verify_merge.check_git_version()


if __name__ == "__main__":
    unittest.main()
