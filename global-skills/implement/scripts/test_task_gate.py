#!/usr/bin/env python3
"""Exercise task_gate behaviour with independent review provenance and Prettier spacing."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

VERIFY_SCRIPTS = Path(__file__).resolve().parents[2] / "verify-plan" / "scripts"
sys.path.insert(0, str(VERIFY_SCRIPTS))
import plan_history  # noqa: E402
import plan_operations  # noqa: E402
import review_gate  # noqa: E402

SPEC = importlib.util.spec_from_file_location("task_gate", Path(__file__).with_name("task_gate.py"))
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = module
SPEC.loader.exec_module(module)

PLAN_TEMPLATE = """# Test plan

**Status:** draft | **Updated:** 2026-11-12T12:00:00Z
**Authors:** Codex (GPT-6.1 Sol High) | **Created:** 2026-11-12T12:00:00Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal

**Current behaviour:** Old.
**Target behaviour:** New.

## Scope

**In scope**
- Change A

## Codebase context

- **Tests:** `bun test`

## Technical decisions

| Decision | Chosen approach and rationale | Rejected alternative / trade-off |
| --- | --- | --- |
| D1 | Use X | Not Y |

## Specification changes

- [ ] `specification/example.md` §1 — Example rule; status target → implemented

## Implementation tasks

### T1 — First
- **Depends on:** None
- **Likely files:** None
- **Must not touch:** None
- **Acceptance criteria:**
  - [ ] First condition
- **Progress:** [ ] Not started

### T2 — Second
- **Depends on:** T1
- **Likely files:** None
- **Must not touch:** None
- **Acceptance criteria:**
  - [ ] Second condition
- **Progress:** [ ] Not started

## Verification and definition of done
- [ ] All checks passed

## Risks and open questions
- **Blocking:** None

## Plan review history
| Reviewed (UTC) | Agent (model) | Decision | Findings |
| --- | --- | --- | --- |

## Implementation and verification log
| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| --- | --- | --- | --- |
| — | — | — | Not started |
"""


class TaskGateTests(unittest.TestCase):
    def make_ready(self, text: str = PLAN_TEMPLATE) -> Path:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        path = Path(self._tmp.name) / "plan.md"
        path.write_text(text, encoding="utf-8")
        review_gate.record(path, "submit", "Codex", "GPT-6.1 Sol High", "")
        review_gate.record(path, "approve", "Claude Code", "Claude Opus 5.5 Extra", "Approved")
        return path

    def test_preflight_rejects_duplicate_review_fix(self):
        path = self.make_ready()
        with path.open("a", encoding="utf-8") as stream:
            stream.write(
                "\n## Review fixes\n\n"
                "- [ ] **R1** `file` `symbol` — open. Test: assertion.\n"
                "- [x] **R1** `file` `symbol` — closed. Test: assertion.\n"
            )
        with self.assertRaisesRegex(ValueError, r"Duplicate R1 at lines \d+ and \d+"):
            module.read_plan(path)

    def test_select_first_ready(self):
        path = self.make_ready()
        status, tasks, _ = module.read_plan(path)
        self.assertIn("OK: T1", module.preflight(status, tasks, None))
        with self.assertRaisesRegex(ValueError, "prerequisite"):
            module.preflight(status, tasks, "T2")

    def test_select_after_dependency_finished(self):
        path = self.make_ready()
        text = path.read_text(encoding="utf-8")
        text = text.replace("- [ ] First condition", "- [x] First condition").replace(
            "- **Progress:** [ ] Not started", "- **Progress:** [x] Complete", 1
        )
        path.write_text(text, encoding="utf-8")
        status, tasks, _ = module.read_plan(path)
        self.assertIn("OK: T2", module.preflight(status, tasks, None))

    def test_reject_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "draft.md"
            path.write_text(PLAN_TEMPLATE, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "requires ready"):
                module.read_plan(path)

    def test_reject_missing_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.md"
            path.write_text(
                PLAN_TEMPLATE.replace("**Depends on:** T1", "**Depends on:** T9"),
                encoding="utf-8",
            )
            review_gate.record(path, "submit", "Codex", "GPT-6.1 Sol High", "")
            review_gate.record(path, "approve", "Claude Code", "Claude Opus 5.5 Extra", "OK")
            with self.assertRaisesRegex(ValueError, "missing T9"):
                module.read_plan(path)

    def test_completion_ignores_specification_and_definition_of_done(self):
        path = self.make_ready()
        text = (
            path.read_text(encoding="utf-8")
            .replace("- [ ] First condition", "- [x] First condition")
            .replace("- [ ] Second condition", "- [x] Second condition")
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
        )
        path.write_text(text, encoding="utf-8")
        status, tasks, full_text = module.read_plan(path, require_ready=False)
        self.assertEqual("COMPLETE", module.completion_gate(status, tasks, full_text))
        self.assertEqual(
            "COMPLETE",
            module.completion_gate(
                status, tasks, full_text.replace("## Specification changes", "## Unrelated")
            ),
        )

        done_text = text.replace(
            "- [ ] `specification/example.md`", "- [x] `specification/example.md`"
        )
        path.write_text(done_text, encoding="utf-8")
        status, tasks, full_text = module.read_plan(path, require_ready=False)
        self.assertEqual("COMPLETE", module.completion_gate(status, tasks, full_text))

    def test_escalation_and_review_priority(self):
        path = self.make_ready()
        status, tasks, text = module.read_plan(path)
        extra = "\n## Escalations\n\n- [ ] **E1 (T2):** Blocked\n\n## Review fixes\n\n- [ ] **R1** `file` `symbol` — defect. Test: assertion.\n"
        self.assertIn("OK: R1", module.preflight(status, tasks, None, text + extra))
        with self.assertRaisesRegex(ValueError, "escalation"):
            module.preflight(status, tasks, "T2", text + extra)
        self.assertIn("OK: T1", module.preflight(status, tasks, "T1", text + extra))
        self.assertIn("OK: R1", module.preflight("implemented", tasks, "R1", text + extra))
        with self.assertRaises(ValueError):
            module.preflight("implemented", tasks, "T1", text + extra)
        with self.assertRaises(ValueError):
            module.preflight(
                status, tasks, "R1", (text + extra).replace("- [ ] **R1**", "- [x] **R1**")
            )

    def test_open_items_prevent_completion(self):
        path = self.make_ready()
        text = (
            path.read_text()
            .replace("- [ ] First condition", "- [x] First condition")
            .replace("- [ ] Second condition", "- [x] Second condition")
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
        )
        path.write_text(text)
        status, tasks, text = module.read_plan(path)
        for extra in (
            "\n## Escalations\n- [ ] **E1 (T1):** issue\n",
            "\n## Review fixes\n- [ ] **R1** `file` `symbol` — issue. Test: assertion.\n",
        ):
            with self.assertRaises(ValueError):
                module.completion_gate(status, tasks, text + extra)
        self.assertIn("DONE", module.preflight(status, tasks, None, text))

    def test_mark_implemented_requires_completion_and_logs(self):
        path = self.make_ready()
        with patch.object(
            sys,
            "argv",
            [
                "task_gate",
                str(path),
                "--mark-implemented",
                "--agent",
                "Builder",
                "--model",
                "Model",
            ],
        ):
            self.assertEqual(module.main(), 1)
        text = (
            path.read_text()
            .replace("- [ ] First condition", "- [x] First condition")
            .replace("- [ ] Second condition", "- [x] Second condition")
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
        )
        path.write_text(text)
        with patch.object(
            sys,
            "argv",
            [
                "task_gate",
                str(path),
                "--mark-implemented",
                "--agent",
                "Builder",
                "--model",
                "Model",
            ],
        ):
            self.assertEqual(module.main(), 0)
        self.assertEqual(review_gate.metadata(path.read_text())["status"], "implemented")
        self.assertIn("| Implement | Builder (Model) | Marked implemented |", path.read_text())

    def test_open_progress_and_criteria_block_completion(self):
        path = self.make_ready()
        status, tasks, text = module.read_plan(path)
        with self.assertRaises(ValueError):
            module.completion_gate(status, tasks, text)
        text = text.replace("- [ ] First condition", "- [x] First condition").replace(
            "- [ ] Second condition", "- [x] Second condition"
        )
        path.write_text(text)
        status, tasks, text = module.read_plan(path)
        with self.assertRaises(ValueError):
            module.completion_gate(status, tasks, text)

    def test_completed_escalation_does_not_block(self):
        path = self.make_ready()
        status, tasks, text = module.read_plan(path)
        text += "\n## Escalations\n- [x] **E1 (T1):** resolved\n"
        self.assertIn("OK: T1", module.preflight(status, tasks, "T1", text))

    def test_hash_mismatch_is_refused(self):
        path = self.make_ready()
        path.write_text(
            path.read_text().replace(
                "**Current behaviour:** Old.", "**Current behaviour:** changed."
            )
        )
        with self.assertRaises(ValueError):
            module.read_plan(path)

    def test_unapproved_statuses_are_refused(self):
        path = self.make_ready()
        for status in ("stub", "draft", "ready-for-review"):
            text = PLAN_TEMPLATE.replace("**Status:** draft", f"**Status:** {status}")
            path.write_text(text)
            with self.subTest(status=status), self.assertRaises(ValueError):
                module.read_plan(path)

    def test_mark_implemented_refuses_nonready(self):
        path = self.make_ready()
        path.write_text(PLAN_TEMPLATE)
        with patch.object(
            sys,
            "argv",
            [
                "task_gate",
                str(path),
                "--mark-implemented",
                "--agent",
                "Builder",
                "--model",
                "Model",
            ],
        ):
            self.assertEqual(module.main(), 1)

    def complete_all(self, path: Path) -> None:
        path.write_text(
            path.read_text()
            .replace("- [ ] First condition", "- [x] First condition")
            .replace("- [ ] Second condition", "- [x] Second condition")
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
        )

    def mark(self, path: Path, *argv: str, env: dict[str, str] | None = None) -> int:
        clean = {k: v for k, v in os.environ.items() if k not in {"AGENT_NAME", "AGENT_MODEL"}}
        clean.update(env or {})
        with (
            patch.dict(os.environ, clean, clear=True),
            patch.object(sys, "argv", ["task_gate", str(path), "--mark-implemented", *argv]),
        ):
            with (
                contextlib.redirect_stderr(io.StringIO()),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                return module.main()

    def test_mark_implemented_flags_env_and_combination(self):
        both = {"AGENT_NAME": "claude", "AGENT_MODEL": "Env"}
        cases = (
            (("--agent", "chatgpt", "--model", "Flag"), {}, "| Implement | Codex (Flag) |"),
            ((), both, "| Implement | Claude Code (Env) |"),
            (("--agent", "Builder"), both, "| Implement | Builder (Env) |"),
            (("--agent", "Builder", "--model", "Flag"), both, "| Implement | Builder (Flag) |"),
        )
        for argv, env, expected in cases:
            with self.subTest(argv=argv, env=env):
                path = self.make_ready()
                self.complete_all(path)
                self.assertEqual(self.mark(path, *argv, env=env), 0)
                self.assertIn(expected, path.read_text())
                self.assertEqual(review_gate.metadata(path.read_text())["status"], "implemented")

    def test_mark_implemented_bad_identity_writes_nothing(self):
        path = self.make_ready()
        self.complete_all(path)
        before = path.read_bytes()
        cases = (
            ((), {}),
            (("--agent", "Builder"), {}),
            (("--model", "M"), {}),
            (("--agent", "", "--model", "M"), {}),
            (("--agent", "B", "--model", " "), {}),
            (("--agent", "B,C", "--model", "M"), {}),
            (("--agent", "B", "--model", "M (x)"), {}),
            ((), {"AGENT_NAME": "B", "AGENT_MODEL": ""}),
        )
        for argv, env in cases:
            with self.subTest(argv=argv, env=env):
                self.assertEqual(self.mark(path, *argv, env=env), 1)
                self.assertEqual(before, path.read_bytes())


SCOPE_PLAN = (
    PLAN_TEMPLATE.replace(
        "- **Depends on:** None\n- **Likely files:** None\n- **Must not touch:** None\n",
        "- **Depends on:** None\n- **Likely files:** `src/`, `docs/*.md`, `exact.txt` — main work\n- **Must not touch:** `locked/`, `secret.txt`\n",
    ).replace(
        "- **Depends on:** T1\n- **Likely files:** None\n- **Must not touch:** None\n",
        "- **Depends on:** T1\n- **Likely files:** `src/two.ts`\n- **Must not touch:** None\n",
    )
    + "\n## Escalations\n\nNone.\n\n## Review fixes\n\n- [ ] **R1** `src/a.ts` `symbol` — restore behaviour. Test: assertion.\n"
)


class GitPlanCase(unittest.TestCase):
    """Temporary Git repository with an approved plan committed on HEAD."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "T")
        self.git("config", "commit.gpgsign", "false")
        self.plan = self.root / "specification" / "plans" / "plan.md"
        self.plan.parent.mkdir(parents=True)
        self.write(".gitignore", "/.agent-workflow/\n")
        self.plan.write_text(self.initial_plan(), encoding="utf-8")
        (self.plan.parent / "README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| [plan.md](plan.md) | draft | Codex (GPT-6.1 Sol High) | — | Fixture |\n",
            encoding="utf-8",
        )
        review_gate.record(self.plan, "submit", "Codex", "GPT-6.1 Sol High", "")
        review_gate.record(self.plan, "approve", "Claude Code", "Claude Opus 5.5 Extra", "Approved")
        self.write("src/a.ts", "/** Doc. */\nexport function a() {}\n")
        self.write("locked/x.txt", "x\n")
        self.write("conflict.txt", "base\n")
        self.commit("base")

    def initial_plan(self) -> str:
        return SCOPE_PLAN

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=self.root, check=check, capture_output=True)

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def write(self, rel: str, content: str | bytes) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def run_gate(self, *argv: str, plan: Path | None = None) -> tuple[int, str, str]:
        clean = {k: v for k, v in os.environ.items() if k not in {"AGENT_NAME", "AGENT_MODEL"}}
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.dict(os.environ, clean, clear=True),
            patch.object(sys, "argv", ["task_gate", str(plan or self.plan), *argv]),
        ):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = module.main()
                except SystemExit as exc:
                    code = int(exc.code)
        return code, out.getvalue(), err.getvalue()

    def scope(self, tid: str = "T1") -> tuple[int, str, str]:
        return self.run_gate("--check-scope", "--task", tid)

    def complete(self, tid: str = "T1", evidence: str = "tests passed") -> tuple[int, str, str]:
        return self.run_gate(
            "--complete", tid, "--evidence", evidence, "--agent", "claude", "--model", "Builder"
        )

    def assert_blocked(self, result: tuple[int, str, str], *fragments: str) -> None:
        code, _, err = result
        self.assertEqual(1, code, err)
        self.assertIn("BLOCKED:", err)
        for fragment in fragments:
            self.assertIn(fragment, err)


class ScopeFieldTests(unittest.TestCase):
    def test_grammar_accepts_none_paths_and_prose(self):
        self.assertEqual([], module.parse_path_field("None", "f"))
        self.assertEqual([], module.parse_path_field("None — nothing", "f"))
        self.assertEqual(
            ["a/b.ts", "c/*.md"], module.parse_path_field("`a/b.ts`, `c/*.md` — why, really", "f")
        )

    def test_malformed_rules_are_refused(self):
        for raw in (
            "free text",
            "`a` and `b`",
            "`/abs`",
            "`../up`",
            "`a/../b`",
            "`a` b",
            "",
            "`a`,",
            "None of this",
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                module.parse_path_field(raw, "f")

    def test_matching_rules(self):
        self.assertTrue(module.path_matches("src/a.ts", "src"))
        self.assertTrue(module.path_matches("src/a.ts", "src/"))
        self.assertFalse(module.path_matches("srcx/a.ts", "src"))
        self.assertTrue(module.path_matches("docs/sub/b.md", "docs/*.md"))
        self.assertFalse(module.path_matches("docs/b.txt", "docs/*.md"))
        self.assertTrue(module.path_matches("exact.txt", "exact.txt"))
        self.assertFalse(module.path_matches("Exact.txt", "exact.txt"))

    def test_review_fix_rules(self):
        text = SCOPE_PLAN
        self.assertEqual((["src/a.ts"], []), module.scope_rules(text, "R1"))
        for bad in ("`src/*.ts` `sym`", "`src/a.ts` `a/b`", "`src/a.ts`"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                module.scope_rules(text.replace("`src/a.ts` `symbol`", bad), "R1")

    def test_plan_wide_denial_is_inherited(self):
        text = SCOPE_PLAN.replace("**In scope**", "**Must not touch:** `vendor/`\n\n**In scope**")
        self.assertEqual(["locked/", "secret.txt", "vendor/"], module.scope_rules(text, "T1")[1])
        self.assertEqual(["vendor/"], module.scope_rules(text, "R1")[1])

    def test_ambiguous_task_field_refused(self):
        with self.assertRaises(ValueError):
            module.scope_rules(SCOPE_PLAN.replace("`src/two.ts`", "the two file"), "T2")


class ScopeGateTests(GitPlanCase):
    def test_plan_wide_scope_rejects_duplicates_and_applies_single_restriction(self):
        approved = self.plan.read_text()
        globally_protected = approved.replace(
            "## Scope\n", "## Scope\n**Must not touch:** `src/a.ts`\n"
        )
        duplicate = globally_protected.replace("## Scope\n", "## Scope\n**Must not touch:** None\n")
        self.write("src/a.ts", "/** Changed. */\nexport function a() {}\n")
        for text, diagnostic in (
            (duplicate, "Duplicate plan-wide"),
            (globally_protected, "src/a.ts"),
        ):
            with self.subTest(diagnostic=diagnostic):
                # Simulate a structurally ambiguous approval issued by an older gate.
                stamped = review_gate.substitute_metadata(
                    text, digest=review_gate.fingerprint(text)
                )
                self.plan.write_text(stamped)
                self.assert_blocked(self.scope(), diagnostic)
                self.assertEqual(self.plan.read_text(), stamped)

    def test_main_conflict_entries_are_found_by_their_symbol_checked_or_not(self):
        text = (
            "## Review fixes\n\n"
            "- [ ] **R1** `a.txt` `main-conflict` — open. Test: ok.\n"
            "- [x] **R2** `b.txt` `main-conflict` — done. Test: ok.\n"
            "- [ ] **R3** `c.txt` `symbol` — ordinary. Test: ok.\n"
        )
        self.assertEqual({"R1": "a.txt", "R2": "b.txt"}, module.main_conflict_entries(text))
        self.assertEqual({}, module.main_conflict_entries("## Review fixes\n\nNone.\n"))

    def test_merge_mode_ignores_what_only_the_merged_branch_changed(self):
        branch = self.git("branch", "--show-current").stdout.decode().strip()
        self.git("switch", "-q", "-c", "side")
        self.write("conflict.txt", "side\n")
        self.write("from_main.ts", "export const x: any = 1;\n")
        self.commit("side")
        self.git("switch", "-q", branch)
        self.write("conflict.txt", "mine\n")
        self.commit("mine")
        self.git("merge", "--no-ff", "--no-commit", "side", check=False)
        self.assert_blocked(self.scope(), "Unmerged path")
        self.write("conflict.txt", "resolved\n")
        self.git("add", "-A")
        code, out, err = self.scope()
        self.assertEqual(0, code, err)
        self.assertIn("SCOPE OK: T1 (1 changed path(s)", out)
        self.assertIn("conflict.txt: outside Likely files", err)
        self.assertNotIn("from_main.ts", out + err)

    def test_clean_tree_and_allowed_changes_pass(self):
        self.assertEqual(0, self.scope()[0])
        self.write("src/new.ts", "export const n = 1;\n")
        self.write("docs/sub/b.md", "b\n")
        code, out, err = self.scope()
        self.assertEqual(0, code, err)
        self.assertIn("SCOPE OK", out)
        self.assertEqual("", err)

    def test_likely_miss_only_warns(self):
        self.write("other/c.txt", "c\n")
        code, out, err = self.scope()
        self.assertEqual(0, code)
        self.assertIn("WARNING: other/c.txt: outside Likely files", err)

    def test_plan_and_index_exempt_from_warnings_but_not_denial(self):
        self.plan.write_text(self.plan.read_text() + "\n", encoding="utf-8")
        (self.plan.parent / "README.md").write_text("changed\n", encoding="utf-8")
        code, _, err = self.scope()
        self.assertEqual((0, ""), (code, err))

    def test_forbidden_paths_block_in_every_state(self):
        self.write("secret.txt", "s\n")
        self.assert_blocked(self.scope(), "secret.txt: matches Must not touch")
        (self.root / "secret.txt").unlink()
        self.write("locked/new.txt", "n\n")
        self.git("add", "locked/new.txt")
        self.assert_blocked(self.scope(), "locked/new.txt")
        self.git("reset", "-q")
        (self.root / "locked/new.txt").unlink()
        self.assertEqual(0, self.scope()[0])
        (self.root / "locked/x.txt").unlink()
        self.assert_blocked(self.scope(), "locked/x.txt")

    def test_staged_change_cancelled_in_worktree_still_counts(self):
        self.write("secret.txt", "s\n")
        self.git("add", "secret.txt")
        (self.root / "secret.txt").unlink()
        self.assert_blocked(self.scope(), "secret.txt")

    def test_both_rename_endpoints_are_evaluated(self):
        self.git("mv", "locked/x.txt", "src/x.txt")
        self.assert_blocked(self.scope(), "locked/x.txt: matches")
        self.git("reset", "-q", "--hard")
        self.write("src/y.txt", "y\n")
        self.commit("y")
        self.git("mv", "src/y.txt", "locked/y.txt")
        self.assert_blocked(self.scope(), "locked/y.txt: matches")

    def test_spaces_and_unusual_paths(self):
        self.write("src/with space.ts", "export const ok = 1;\n")
        self.write("src/ünï.ts", "export const ok = 1;\n")
        self.assertEqual(0, self.scope()[0])
        self.write("src/with space.ts", "export const bad: any = 1;\n")
        self.git("add", "src/with space.ts")
        self.assert_blocked(self.scope(), "src/with space.ts:1 (staged)")
        self.write('src/q"uote.ts', "export const bad = 1 as any;\n")
        self.git("add", "-A")
        self.assert_blocked(self.scope(), 'src/q"uote.ts:1 (staged)')

    def test_merge_conflict_blocks(self):
        self.git("checkout", "-q", "-b", "side")
        self.write("conflict.txt", "side\n")
        self.commit("side")
        self.git("checkout", "-q", "-")
        self.write("conflict.txt", "main\n")
        self.commit("main")
        self.git("merge", "side", check=False)
        self.assert_blocked(self.scope(), "Unmerged path")

    def test_missing_head_blocks(self):
        other = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(other, ignore_errors=True))
        subprocess.run(["git", "init", "-q"], cwd=other, check=True)
        copied = other / "plan.md"
        copied.write_bytes(self.plan.read_bytes())
        code, _, err = self.run_gate("--check-scope", "--task", "T1", plan=copied)
        self.assertEqual(1, code)
        self.assertIn("BLOCKED:", err)

    def test_not_a_git_worktree_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            copied = Path(tmp) / "plan.md"
            copied.write_bytes(self.plan.read_bytes())
            env = {"GIT_CEILING_DIRECTORIES": str(Path(tmp).parent)}
            with patch.dict(os.environ, env):
                code, _, err = self.run_gate("--check-scope", "--task", "T1", plan=copied)
        self.assertEqual(1, code)

    def test_staged_suppression_reversed_in_worktree_blocks(self):
        original = (self.root / "src/a.ts").read_text()
        self.write("src/a.ts", original + "// @ts-ignore\nconst x = 1;\n")
        self.git("add", "src/a.ts")
        self.write("src/a.ts", original)
        self.assert_blocked(self.scope(), "src/a.ts:3 (staged)")

    def test_staged_and_unstaged_suppressions_both_reported(self):
        original = (self.root / "src/a.ts").read_text()
        self.write("src/a.ts", original + "const a: any = 1;\n")
        self.git("add", "src/a.ts")
        self.write("src/a.ts", original + "const a: any = 1;\nconst b = 2 as any;\n")
        code, _, err = self.scope()
        self.assertEqual(1, code)
        self.assertIn("src/a.ts:3 (staged)", err)
        self.assertIn("src/a.ts:4 (unstaged)", err)
        self.assertNotIn("src/a.ts:3 (unstaged)", err)

    def test_colour_configuration_cannot_hide_suppressions(self):
        original = (self.root / "src/a.ts").read_text()
        for key in ("color.ui", "color.diff"):
            with self.subTest(key=key):
                self.git("config", key, "always")
                self.write("src/a.ts", original + "const a: any = 1;\n")
                self.git("add", "src/a.ts")
                self.write("src/a.ts", original + "const a: any = 1;\nconst b = 2 as any;\n")
                code, out, err = self.scope()
                self.assertEqual(1, code, out)
                self.assertIn("BLOCKED:", err)
                self.assertIn("src/a.ts:3 (staged)", err)
                self.assertIn("src/a.ts:4 (unstaged)", err)
                self.git("reset", "-q")
                self.write("src/a.ts", original)
                self.git("config", "--unset", key)

    def test_diff_layout_configuration_keeps_paths_and_line_numbers(self):
        self.write("src/a.ts", "/** Doc. */\n\nexport function a() {}\n")
        self.commit("blank context")
        settings = (
            ("diff.suppressBlankEmpty", "true"),
            ("diff.srcPrefix", "SRC/"),
            ("diff.dstPrefix", "DST/"),
        )
        for key, value in settings:
            self.git("config", key, value)
        self.write("src/a.ts", "/** Doc. */\n\nexport function a() {}\nconst a: any = 1;\n")
        self.git("add", "src/a.ts")
        self.write(
            "src/a.ts",
            "/** Doc. */\n\nexport function a() {}\nconst a: any = 1;\nconst b = 2 as any;\n",
        )
        code, _, err = self.scope()
        self.assertEqual(1, code, err)
        self.assertIn("src/a.ts:4 (staged)", err)
        self.assertIn("src/a.ts:5 (unstaged)", err)
        self.assertNotIn("Unexpected Git diff", err)

    def test_unparsed_diff_output_fails_closed(self):
        coloured = (
            b"\x1b[1mdiff --git a/src/a.ts b/src/a.ts\x1b[m\n\x1b[32m+const a: any = 1;\x1b[m\n"
        )
        with self.assertRaisesRegex(ValueError, "before file header"):
            module.parse_patch(coloured, "staged")
        self.assertEqual([], module.parse_patch(b"", "staged"))

    def test_untracked_suppression_blocks(self):
        for index, text in enumerate(
            ("let a: any;", "// @ts-expect-error\nlet b;", "const c = d as any;")
        ):
            with self.subTest(text=text):
                self.write(f"src/u{index}.ts", "\n" + text + "\n")
                self.assert_blocked(self.scope(), f"src/u{index}.ts:2 (untracked)")
                (self.root / f"src/u{index}.ts").unlink()

    def test_removed_only_and_test_files_pass(self):
        self.write("src/b.ts", "const x: any = 1;\n")
        self.commit("b")
        self.write("src/b.ts", "")
        self.write("src/c.test.ts", "const y: any = 1;\n")
        self.write("src/c.spec.ts", "const y: any = 1;\n")
        self.write("src/__tests__/d.ts", "const y: any = 1;\n")
        self.write("src/tests/e.ts", "const y: any = 1;\n")
        self.write("src/notes.md", "as any\n")
        code, _, err = self.scope()
        self.assertEqual(0, code, err)

    def test_tsdoc_loss_warns_only(self):
        self.write("src/a.ts", "export function a() {}\n")
        code, _, err = self.scope()
        self.assertEqual(0, code)
        self.assertIn("TSDoc comment may have been lost", err)

    def test_binary_and_unreadable_typescript_block(self):
        self.write("src/bin.ts", b"\x00\x01")
        self.assert_blocked(self.scope(), "src/bin.ts (untracked)")
        self.write("src/bin.ts", b"\xff\xfe\n")
        self.assert_blocked(self.scope(), "src/bin.ts (untracked)")
        self.git("add", "src/bin.ts")
        (self.root / "src/bin.ts").unlink()
        self.assert_blocked(self.scope(), "src/bin.ts (staged)")

    def test_untracked_symlink_outside_repository_blocks(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (self.root / "src").mkdir(exist_ok=True)
        os.symlink(outside, self.root / "src" / "link")
        self.assert_blocked(self.scope(), "escapes the repository")
        (self.root / "src" / "link").unlink()
        os.symlink(self.root / "src" / "a.ts", self.root / "src" / "inside")
        self.assertEqual(0, self.scope()[0])

    def test_eligibility_refusals(self):
        self.assert_blocked(self.scope("T9"), "Unknown task")
        self.assert_blocked(self.scope("R9"), "Unknown review fix")
        self.assert_blocked(self.scope("T2"), "prerequisite")
        self.assertEqual(2, self.run_gate("--check-scope")[0])
        self.assertEqual(2, self.run_gate("--check-scope", "--task", "T1", "--check-complete")[0])


class CompletionTests(GitPlanCase):
    def test_mark_implemented_retry_requires_matching_index_without_writing(self):
        for item in ("R1", "T1", "T2"):
            self.assertEqual(self.complete(item)[0], 0)
        self.assertEqual(
            module.mark_implemented(self.plan, "Claude Code", "Builder"), "IMPLEMENTED"
        )
        before = self.plan.read_bytes()
        index = self.plan.with_name("README.md")
        current = index.read_text()
        self.assertIn("NOOP", module.mark_implemented(self.plan, None, None))
        self.assertEqual((self.plan.read_bytes(), index.read_text()), (before, current))
        row = current.splitlines(keepends=True)[-1]
        cases = (
            (row.replace("| implemented |", "| ready |"), "expected implemented"),
            ("", "no row"),
            (row + row, "Duplicate"),
        )
        for replacement, error in cases:
            with self.subTest(error=error):
                changed = current.replace(row, replacement)
                index.write_text(changed)
                with self.assertRaisesRegex(ValueError, error):
                    module.mark_implemented(self.plan, None, None)
                self.assertEqual((self.plan.read_bytes(), index.read_text()), (before, changed))

    def test_complete_task_ticks_only_own_fields(self):
        os.chmod(self.plan, 0o640)
        before = self.plan.read_text()
        code, out, err = self.complete("T1", "ran suite | all\nline two")
        self.assertEqual(0, code, err)
        after = self.plan.read_text()
        self.assertEqual(review_gate.fingerprint(before), review_gate.fingerprint(after))
        review_gate.check(after, require_ready=True)
        self.assertEqual(0o640, stat.S_IMODE(self.plan.stat().st_mode))
        self.assertIn("- [x] First condition", after)
        self.assertIn("- [ ] Second condition", after)
        self.assertIn("- [ ] `specification/example.md`", after)
        self.assertIn("- [ ] All checks passed", after)
        self.assertRegex(
            after, r"- \*\*Progress:\*\* \[x\] Completed \(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\)"
        )
        self.assertEqual(1, after.count("[ ] Not started"))
        self.assertRegex(
            after, r"\| T1 \| Claude Code \(Builder\) \| ran suite \\\| all line two \|\n"
        )
        removed = [l for l in before.splitlines() if l not in after.splitlines()]
        added = [l for l in after.splitlines() if l not in before.splitlines()]
        self.assertIn("  - [ ] First condition", removed)
        self.assertTrue(
            all(l == "  - [ ] First condition" or l.startswith("**Status:**") for l in removed),
            removed,
        )
        self.assertIn(len(added), (3, 4), added)
        self.assertEqual([], list(self.plan.parent.glob(".*.tmp")))

    def test_complete_review_fix_at_implemented(self):
        text = self.plan.read_text().replace("**Status:** ready", "**Status:** implemented", 1)
        self.plan.write_text(text, encoding="utf-8")
        self.assertEqual(0, self.scope("R1")[0])
        before = self.plan.read_text()
        code, _, err = self.complete("R1")
        self.assertEqual(0, code, err)
        after = self.plan.read_text()
        self.assertIn("- [x] **R1** `src/a.ts`", after)
        self.assertIn("- [ ] First condition", after)
        self.assertEqual(review_gate.fingerprint(before), review_gate.fingerprint(after))
        self.assertIn("| R1 | Claude Code (Builder) | tests passed |", after)
        self.assert_blocked(self.complete("T1"), "only ready plans")
        self.assert_blocked(self.complete("R1"), "already complete")

    def test_refusals_leave_plan_untouched(self):
        original = self.plan.read_bytes()
        cases = [
            ("T9", "ok", "Unknown task"),
            ("R9", "ok", "Unknown review fix"),
            ("T2", "ok", "prerequisite"),
            ("T1", "   ", "must not be empty"),
        ]
        for tid, evidence, expected in cases:
            with self.subTest(tid=tid, evidence=evidence):
                self.assert_blocked(self.complete(tid, evidence), expected)
                self.assertEqual(original, self.plan.read_bytes())
        with_e = original.decode().replace(
            "## Escalations\n\nNone.", "## Escalations\n\n- [ ] **E1 (T1):** blocked"
        )
        self.plan.write_text(with_e, encoding="utf-8")
        self.assert_blocked(self.complete("T1"), "open escalation")
        self.plan.write_text(
            original.decode().replace("**Current behaviour:** Old.", "**Current behaviour:** New."),
            encoding="utf-8",
        )
        tampered = self.plan.read_bytes()
        self.assert_blocked(self.complete("T1"), "fingerprint")
        self.assertEqual(tampered, self.plan.read_bytes())
        self.plan.write_text(
            original.decode().replace("**Status:** ready", "**Status:** draft", 1), encoding="utf-8"
        )
        self.assertEqual(1, self.complete("T1")[0])
        self.assertEqual([], list(self.plan.parent.glob(".*.tmp")))

    def test_escalation_writes_one_gate_and_log_record(self):
        def escalate(question, subject="T1"):
            return self.run_gate(
                "--escalate",
                subject,
                "--reason",
                "Contract conflict",
                "--question",
                question,
                "--evidence",
                "Observed | mismatch",
                "--agent",
                "Codex",
                "--model",
                "Builder",
            )

        code, out, err = escalate("Which type is right?")
        self.assertEqual(code, 0, err)
        self.assertIn("ESCALATED: E1 (T1)", out)
        self.assert_blocked(self.run_gate("--task", "T1"), "open escalation")
        recorded = self.plan.read_bytes()
        self.assertIn(b"Escalated E1.", recorded)
        self.assertEqual(escalate("Which type is right?")[0], 0)
        self.assertEqual(self.plan.read_bytes(), recorded)
        self.assert_blocked(escalate(" "), "--question must not be empty")
        self.assert_blocked(escalate("Why?", "T9"), "Unknown task")
        self.assertEqual(self.plan.read_bytes(), recorded)
        self.assertIn("ESCALATED: E2 (T1)", escalate("Who owns the schema?")[1])

    def test_escalation_of_review_fix_keeps_implemented_status(self):
        self.plan.write_text(
            self.plan.read_text().replace("**Status:** ready", "**Status:** implemented", 1)
        )
        code, _, err = self.run_gate(
            "--escalate",
            "R1",
            "--reason",
            "Fixture conflict",
            "--question",
            "Which fixture is expected?",
            "--evidence",
            "Fixture output",
            "--agent",
            "Codex",
            "--model",
            "Builder",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("**Status:** implemented", self.plan.read_text())
        self.assert_blocked(self.run_gate("--task", "R1"), "open escalation")

    def verify_with(self, callback):
        self.write("package.json", '{"scripts":{"verify":"true"}}')
        run = subprocess.run

        def during(argv, *args, **kwargs):
            if argv == module.VERIFY_ARGV:
                code = callback()
                return subprocess.CompletedProcess(argv, code)
            return run(argv, *args, **kwargs)

        with patch.object(module.subprocess, "run", side_effect=during):
            return module.verify_task(self.plan, "R1")

    def verify_output(self, code, text):
        self.write("package.json", '{"scripts":{"verify":"true"}}')
        run = subprocess.run

        def during(argv, *args, **kwargs):
            if argv == module.VERIFY_ARGV:
                return subprocess.CompletedProcess(argv, code, stdout=text)
            return run(argv, *args, **kwargs)

        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(module.subprocess, "run", side_effect=during),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            result = module.verify_task(self.plan, "R1")
        return result, out.getvalue(), err.getvalue()

    def test_verification_success_prints_short_summary_and_logs_output(self):
        text = "".join(f"line {n}\n\n" for n in range(1, 11))
        code, out, _ = self.verify_output(0, text)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["VERIFIED: R1", "  line 8", "  line 9", "  line 10"])
        log = module.verification_path(self.root, self.plan, "R1").with_suffix(".log")
        self.assertEqual(log.read_text(encoding="utf-8"), text)
        self.assertEqual(
            module.load_verification(module.verification_path(self.root, self.plan, "R1"))["state"],
            "passed",
        )

    def test_verification_failure_prints_tail_and_log_path_to_stderr(self):
        text = "".join(f"line {n}\n" for n in range(1, 301))
        code, out, err = self.verify_output(5, text)
        self.assertEqual(code, 5)
        self.assertEqual(out, "")
        lines = err.splitlines()
        self.assertEqual(len(lines), 121)
        self.assertEqual(lines[0], "line 181")
        self.assertEqual(lines[119], "line 300")
        self.assertRegex(
            lines[120],
            r"^Full output: \.agent-workflow/verification/[0-9a-f]{64}/[0-9a-f]{32}/verify\.log$",
        )
        log = module.verification_path(self.root, self.plan, "R1").with_suffix(".log")
        self.assertEqual(log.read_text(encoding="utf-8"), text)

    def test_single_large_failure_line_is_bounded_and_retrievable(self):
        text = "x" * 100000 + "\n"
        code, _, err = self.verify_output(1, text)
        self.assertEqual(code, 1)
        self.assertLess(len(err), 17000)
        record = module.load_verification(module.verification_path(self.root, self.plan, "R1"))
        self.assertEqual((self.root / record["log"]).read_text(), text)

    def test_legacy_ignores_optional_named_lock(self):
        self.write("script-verification.json", '{"version":1,"toolchain_lock":"absent.lock"}')
        self.assertEqual(self.verify_with(lambda: 0), 0)
        self.assertIn("Observed bun run verify", module.verification_evidence(self.plan, "R1"))

    def test_verification_refuses_success_if_input_changed_during_run(self):
        def edit_input():
            self.write("src/a.ts", "// changed during run\n")
            return 0

        with self.assertRaisesRegex(ValueError, r"changed while the command ran.*src/a\.ts"):
            self.verify_with(edit_input)
        with self.assertRaisesRegex(ValueError, "No successful recorded verification"):
            module.verification_evidence(self.plan, "R1")
        self.assert_blocked(
            self.run_gate(
                "--complete",
                "R1",
                "--use-verification",
                "--evidence",
                "fixture",
                "--agent",
                "Claude Code",
                "--model",
                "Builder",
            ),
            "No successful recorded verification",
        )

    def test_verification_names_file_when_only_its_staged_state_changes(self):
        self.write("src/a.ts", "// edited before verification\n")

        def stage_input():
            self.git("add", "--", "src/a.ts")
            return 0

        with self.assertRaisesRegex(ValueError, r"changed while the command ran.*src/a\.ts"):
            self.verify_with(stage_input)

    def test_verification_refuses_failing_superseded_and_stale_records(self):
        self.assertEqual(self.verify_with(lambda: 7), 7)
        with self.assertRaisesRegex(ValueError, "No successful recorded verification"):
            module.verification_evidence(self.plan, "R1")

        def supersede():
            path = module.verification_path(self.root, self.plan, "R1")
            module.publish_verification(path, {"run": "newer", "state": "running"})
            return 0

        with self.assertRaisesRegex(ValueError, "newer verification"):
            self.verify_with(supersede)
        self.assertEqual(self.verify_with(lambda: 0), 0)
        with self.assertRaisesRegex(ValueError, "No successful recorded verification"):
            module.verification_evidence(self.plan, "T1")
        self.write("src/a.ts", "// changed after verify\n")
        with self.assertRaisesRegex(ValueError, "is stale"):
            module.verification_evidence(self.plan, "R1")

    def test_reverse_finish_preserves_winner_and_both_logs(self):
        self.write("package.json", '{"scripts":{"verify":"true"}}')
        original_run = subprocess.run
        calls = []

        def overlap(argv, *args, **kwargs):
            if argv != module.VERIFY_ARGV:
                return original_run(argv, *args, **kwargs)
            calls.append(len(calls))
            if len(calls) == 1:
                self.assertEqual(module.verify_task(self.plan, "R1"), 0)
                return subprocess.CompletedProcess(argv, 0, stdout="first finished last\n")
            return subprocess.CompletedProcess(argv, 0, stdout="winner\n")

        with (
            patch.object(module.subprocess, "run", side_effect=overlap),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            with self.assertRaisesRegex(ValueError, "newer verification"):
                module.verify_task(self.plan, "R1")
        record_path = module.verification_path(self.root, self.plan, "R1")
        record = module.load_verification(record_path)
        self.assertEqual((self.root / record["log"]).read_text(), "winner\n")
        logs = list((record_path.parent / record_path.stem).glob("*/verify.log"))
        self.assertCountEqual([p.read_text() for p in logs], ["winner\n", "first finished last\n"])
        self.assertEqual(record_path.with_suffix(".log").read_text(), "winner\n")

    def test_opted_in_root_receipt_does_not_certify_external_prose(self):
        text = self.plan.read_text().replace(
            "- **Progress:** [ ] Not started",
            "- **Verification:** checks: root, manual, owner\n- **Required full checks:** root\n- **Progress:** [ ] Not started",
            1,
        )
        text = review_gate.substitute_metadata(text, digest=review_gate.fingerprint(text))
        self.plan.write_text(text)
        self.write("AGENTS.md", "## Verification Commands\n[Inventory](script-verification.json)\n")
        argv = [sys.executable, "-c", "print('root check')"]
        inventory = {
            "version": 1,
            "checks": {
                "root": {"runner": "agent", "scope": "full", "mode": "current", "argv": argv},
                "manual": {"runner": "agent", "scope": "scoped", "mode": "probe", "argv": argv},
                "owner": {"runner": "ci", "scope": "full", "mode": "current", "manual": "CI run"},
            },
            "verify": ["root"],
        }
        self.write("script-verification.json", json.dumps(inventory))
        self.write("package.json", '{"scripts":{"verify":"fixture"}}')
        self.commit("opted-in fixture")
        code, brief, err = self.run_gate("--brief", "T1")
        self.assertEqual(code, 0, err)
        self.assertIn("manual evidence required; owner=agent", brief)
        self.assertIn("manual evidence required; owner=ci", brief)
        self.assert_blocked(
            self.run_gate(
                "--complete", "T1", "--evidence", "prose", "--agent", "Codex", "--model", "Builder"
            ),
            "requires --use-verification",
        )
        original_run = subprocess.run

        def execute(argv_value, *args, **kwargs):
            if argv_value == module.VERIFY_ARGV:
                env = kwargs["env"]
                checks, verify = module.script_verification.manifest(self.root)
                with contextlib.redirect_stdout(io.StringIO()):
                    code = module.script_verification.run_steps(
                        self.root,
                        checks,
                        verify,
                        Path(env["AGENT_WORKFLOW_VERIFY_DIR"]),
                        env["AGENT_WORKFLOW_VERIFY_RUN"],
                    )
                return subprocess.CompletedProcess(argv_value, code, stdout="root done\n")
            return original_run(argv_value, *args, **kwargs)

        with (
            patch.object(module.subprocess, "run", side_effect=execute),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(module.verify_task(self.plan, "T1"), 0)
        code, _, err = self.run_gate(
            "--complete",
            "T1",
            "--use-verification",
            "--evidence",
            "unverified nonempty prose",
            "--agent",
            "Codex",
            "--model",
            "Builder",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("unverified nonempty prose", self.plan.read_text())

    def test_completion_logs_observed_verification_and_manual_evidence(self):
        original = self.plan.read_text().replace("## Goal\n", "## Goal\nSee [guide](old.md).\n")
        old = review_gate.fingerprint_v2_link_targets(original)
        self.assertNotEqual(old, review_gate.fingerprint(original))
        self.plan.write_text(review_gate.substitute_metadata(original, digest=old))
        self.commit("pre-upgrade approval")
        self.assertEqual(self.verify_with(lambda: 0), 0)
        code, _, err = self.run_gate(
            "--complete",
            "R1",
            "--use-verification",
            "--agent",
            "Codex",
            "--model",
            "Builder",
            "--evidence",
            "Reviewed the acceptance assertion",
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Observed bun run verify exit 0", self.plan.read_text())
        self.assertIn("test counts unavailable", self.plan.read_text())
        self.assertIn("Reviewed the acceptance assertion", self.plan.read_text())

    def test_completion_evidence_refuses_relative_markdown_links(self):
        original = self.plan.read_bytes()
        code, _, err = self.run_gate(
            "--complete", "T1", "--evidence", "Badge [![i](a.svg)][r] renders",
            "--agent", "Codex", "--model", "Builder",
        )  # fmt: skip
        self.assertEqual(1, code)
        self.assertIn("--evidence contains Markdown link syntax outside code spans", err)
        self.assertEqual(original, self.plan.read_bytes())

    def test_bad_identity_refused_without_write(self):
        original = self.plan.read_bytes()
        code, _, err = self.run_gate("--complete", "T1", "--evidence", "ok")
        self.assertEqual(1, code)
        self.assertEqual(original, self.plan.read_bytes())

    def test_usage_errors_exit_two(self):
        self.assertEqual(2, self.run_gate("--complete", "T1")[0])
        self.assertEqual(2, self.run_gate("--evidence", "x")[0])
        for extra in (
            ("--task", "T1"),
            ("--check-scope",),
            ("--check-complete",),
            ("--mark-implemented",),
        ):
            with self.subTest(extra=extra):
                self.assertEqual(2, self.run_gate("--complete", "T1", "--evidence", "x", *extra)[0])

    def test_repeated_completion_refused_once_logged(self):
        self.assertEqual(0, self.complete()[0])
        after = self.plan.read_bytes()
        self.assert_blocked(self.complete(), "already marked complete")
        self.assertEqual(after, self.plan.read_bytes())
        self.assertEqual(1, after.decode().count("| T1 |"))

    def test_scope_violation_blocks_completion(self):
        original = self.plan.read_bytes()
        self.write("secret.txt", "s\n")
        self.assert_blocked(self.complete(), "secret.txt")
        self.assertEqual(original, self.plan.read_bytes())

    def test_write_failure_leaves_original_and_no_temp(self):
        original = self.plan.read_bytes()
        with patch.object(module.os, "replace", side_effect=OSError("disk full")):
            self.assert_blocked(self.complete(), "disk full")
        self.assertEqual(original, self.plan.read_bytes())
        self.assertEqual([], list(self.plan.parent.glob(".*.tmp")))

    def test_hash_failure_leaves_original(self):
        original = self.plan.read_bytes()
        real = review_gate.fingerprint
        calls = {"n": 0}

        def flaky(text: str) -> str:
            calls["n"] += 1
            return real(text) if calls["n"] <= 1 else "sha256:" + "0" * 64

        with (
            patch.object(review_gate, "fingerprint", side_effect=flaky),
            patch.object(review_gate, "fingerprint_v2_link_targets", side_effect=flaky),
        ):
            self.assertEqual(1, self.complete()[0])
        self.assertEqual(original, self.plan.read_bytes())

    def test_concurrent_byte_change_aborts(self):
        original = self.plan.read_bytes()
        self.plan.write_bytes(original + b"\nconcurrent\n")
        changed = self.plan.read_bytes()
        with self.assertRaisesRegex(ValueError, "changed while completing"):
            module.atomic_replace(self.plan, original, b"replacement")
        self.assertEqual(changed, self.plan.read_bytes())
        self.assertEqual([], list(self.plan.parent.glob(".*.tmp")))

    def test_crlf_plan_refused(self):
        self.plan.write_bytes(self.plan.read_bytes().replace(b"\n", b"\r\n"))
        before = self.plan.read_bytes()
        self.assert_blocked(self.complete(), "CR characters")
        self.assertEqual(before, self.plan.read_bytes())


def sidecar_split(text: str) -> tuple[str, str]:
    """Move the history sections of a fixture plan into a canonical sidecar."""
    log = re.search(r"^## Implementation and verification log\n.*?(?=^## |\Z)", text, re.M | re.S)
    review = re.search(r"^## Plan review history\n.*?(?=^## |\Z)", text, re.M | re.S)
    body = text.replace(log.group(0), "").replace(review.group(0), "")
    lines = body.rstrip("\n").splitlines()
    pointed = "\n".join(lines[:8] + [plan_history.pointer("plan"), ""] + lines[8:]) + "\n"
    change = "## Change log\n| When (UTC) | Change | Reason |\n| --- | --- | --- |\n"
    sidecar = "# History: Test plan\n\n**Plan:** [../plan.md](../plan.md)\n\n"
    sidecar += log.group(0).rstrip("\n") + "\n\n" + review.group(0).rstrip("\n") + "\n\n" + change
    return pointed, sidecar


class SidecarCompletionTests(GitPlanCase):
    def initial_plan(self) -> str:
        pointed, sidecar = sidecar_split(SCOPE_PLAN)
        (self.plan.parent / "history").mkdir()
        (self.plan.parent / "history/plan.md").write_text(sidecar, encoding="utf-8")
        return pointed

    @property
    def sidecar(self) -> Path:
        return self.plan.parent / "history/plan.md"

    def snapshot(self) -> dict[str, bytes]:
        return {
            name: (self.plan.parent / name).read_bytes()
            for name in ("plan.md", "history/plan.md", "README.md")
        }

    def test_complete_writes_the_log_row_to_the_sidecar(self):
        before = self.plan.read_text()
        code, _, err = self.complete("R1", "ran suite")
        self.assertEqual(0, code, err)
        after = self.plan.read_text()
        self.assertNotIn("## Implementation and verification log", after)
        self.assertIn("- [x] **R1**", after)
        self.assertIn("| R1 | Claude Code (Builder) | ran suite |", self.sidecar.read_text())
        self.assertEqual(review_gate.fingerprint(before), review_gate.fingerprint(after))
        self.assertEqual(0, self.complete("T1")[0])
        self.assertEqual(0, self.complete("T2")[0])
        self.assertEqual(
            "IMPLEMENTED", module.mark_implemented(self.plan, "Claude Code", "Builder")
        )
        self.assertIn("**Status:** implemented", self.plan.read_text())
        self.assertIn("Marked implemented", self.sidecar.read_text())
        self.assertIn("| implemented |", self.plan.with_name("README.md").read_text())
        self.assertIn("NOOP", module.mark_implemented(self.plan, None, None))

    def test_escalation_updates_plan_and_sidecar(self):
        code, out, err = self.run_gate(
            "--escalate", "T1", "--reason", "r", "--question", "q", "--evidence", "e",
            "--agent", "claude", "--model", "Builder",
        )  # fmt: skip
        self.assertEqual(0, code, err)
        self.assertIn("**E1 (T1):**", self.plan.read_text())
        self.assertIn("Escalated E1.", self.sidecar.read_text())

    def test_failure_after_the_first_write_leaves_every_file_unchanged(self):
        real = plan_operations.replace
        for steps, label in ((2, "two files"), (3, "three files")):
            with self.subTest(label):
                if steps == 3:
                    for item in ("R1", "T1", "T2"):
                        self.assertEqual(self.complete(item)[0], 0)
                before = self.snapshot()
                calls = {"count": 0}

                def failing(path, expected, contents):
                    calls["count"] += 1
                    if calls["count"] == steps + 1:
                        raise OSError("injected failure")
                    return real(path, expected, contents)

                with patch.object(plan_operations, "replace", side_effect=failing):
                    if steps == 2:
                        code, _, err = self.complete("R1")
                        self.assertEqual(1, code, err)
                    else:
                        with self.assertRaises(OSError):
                            module.mark_implemented(self.plan, "Claude Code", "Builder")
                self.assertEqual(before, self.snapshot())
                self.assertFalse((self.root / ".agent-workflow/operations/pending.json").exists())


class BriefTests(GitPlanCase):
    @staticmethod
    def compact_fixture(kind):
        if kind == "web":
            first, second, invariant = (
                "WASM toolchain and packed consumer",
                "release dry run and tarball",
                "Keep public WASM and package contracts.",
            )
        else:
            first, second, invariant = (
                "browser artifact and content integrity",
                "service worker and deployment",
                "Keep Help integrity and browser compatibility.",
            )
        filler = "\n".join(
            f"{kind} unrelated architecture clause {n}: " + "detail " * 10 for n in range(25)
        )
        declarations = (
            "### Task brief requirements\n\n"
            "- **GLOBAL-1:** **Applies:** all | **Source:** `docs/invariants.md#global` — Preserve global invariant.\n"
            "- **LOCAL-1:** **Applies:** T1 | **Source:** `src/one.py:12` — Preserve first clause.\n"
            "- **LOCAL-2:** **Applies:** T2 | **Source:** `src/two.py:24` — Preserve second clause.\n\n"
        )
        text = SCOPE_PLAN.replace(
            "## Specification changes", filler + "\n\n" + declarations + "## Specification changes"
        )
        text = text.replace(
            "- [ ] First condition\n- **Progress:**",
            "- [ ] First condition\n- **Requirements:** LOCAL-1\n- **Progress:**",
        )
        text = text.replace(
            "- [ ] Second condition\n- **Progress:**",
            "- [ ] Second condition\n- **Requirements:** LOCAL-2\n- **Progress:**",
        )
        text = text.replace("### T1 — First", f"### T1 — {first}").replace(
            "### T2 — Second", f"### T2 — {second}"
        )
        if kind == "app":
            text = text.replace("- **Depends on:** T1", "- **Depends on:** None", 1)
        text = text.replace(
            "**In scope**\n- Change A",
            f"**In scope**\n- Change A\n\n**Constraints and invariants**\n- {invariant}",
        )
        return text.replace(
            "## Escalations\n\nNone.",
            "## Escalations\n\n- [ ] **E1 (T1):** Open decision.\n- [x] **E2 (T2):** Closed decision.\n- [ ] **E3 (T2):** Unrelated decision.\n- [ ] **E4 (T2):** **Environment evidence:** Shared blocker.\n- [ ] **E5 (T2):** **Plan-wide:** Shared decision.",
        )

    def test_compact_briefs_preserve_applicable_clauses_and_reduce_size(self):
        for kind in ("web", "app"):
            text = self.compact_fixture(kind)
            compact = module.brief_text(text, "T1")
            legacy = module.brief_text(
                text.replace("### Task brief requirements", "### Unannotated requirements")
                .replace("- **Requirements:** LOCAL-1\n", "")
                .replace("- **Requirements:** LOCAL-2\n", ""),
                "T1",
            )
            invariant = (
                "Keep public WASM and package contracts."
                if kind == "web"
                else "Keep Help integrity and browser compatibility."
            )
            task = (
                "WASM toolchain and packed consumer"
                if kind == "web"
                else "browser artifact and content integrity"
            )
            for phrase in (
                invariant,
                task,
                "Preserve global invariant.",
                "`docs/invariants.md#global`",
                "Preserve first clause.",
                "`src/one.py:12`",
                "Open decision.",
                "Shared blocker.",
                "Shared decision.",
                "First condition",
            ):
                self.assertIn(phrase, compact)
            for phrase in (
                "Preserve second clause.",
                "Closed decision.",
                "Unrelated decision.",
                "Second condition",
                "unrelated architecture clause",
            ):
                self.assertNotIn(phrase, compact)
            before, after = len(legacy.encode()), len(compact.encode())
            print(f"COMPACT {kind}: legacy={before} bytes compact={after} bytes")
            self.assertLessEqual(after * 100, before * 70)
            t2_brief = module.brief_text(text, "T2")
            self.assertEqual("Open decision." in t2_brief, kind == "web")
            self.assertNotEqual(
                review_gate.fingerprint(text),
                review_gate.fingerprint(text.replace("**Applies:** T1 |", "**Applies:** all |")),
            )

    def test_compact_rejects_invalid_associations_and_locators(self):
        text = self.compact_fixture("web")
        for variant in (
            text.replace("- **Requirements:** LOCAL-1\n", ""),
            text.replace("- **Requirements:** LOCAL-1", "- **Requirements:** MISSING"),
            text.replace("- **Requirements:** LOCAL-1", "- **Requirements:** LOCAL-2"),
            text.replace("`src/one.py:12`", "`../outside:12`"),
            text.replace("**Applies:** T1 |", "**Applies:** T9 |"),
            text.replace("- **Requirements:** LOCAL-1", "- **Requirements:** LOCAL-1, LOCAL-1"),
            text.replace("- **LOCAL-2:**", "- **LOCAL-1:**"),
        ):
            with self.subTest(variant=variant[:100]), self.assertRaises(ValueError):
                module.brief_text(variant, "T1")

    def test_none_still_includes_global_requirements(self):
        text = self.compact_fixture("app")
        text = text.replace(
            "- **LOCAL-2:** **Applies:** T2 | **Source:** `src/two.py:24` — Preserve second clause.\n",
            "",
        )
        text = text.replace("- **Requirements:** LOCAL-2", "- **Requirements:** None")
        brief = module.brief_text(text, "T2")
        self.assertIn("Preserve global invariant.", brief)
        self.assertNotIn("Preserve first clause.", brief)

    def test_brief_prints_orientation_sections_and_selected_task_only(self):
        before = self.plan.read_bytes()
        code, out, err = self.run_gate("--brief", "T2")
        self.assertEqual((code, err), (0, ""))
        for kept in (
            "## Goal",
            "## Scope",
            "## Technical decisions",
            "## Risks and open questions",
        ):
            self.assertIn(kept, out)
        self.assertIn("### T2 — Second", out)
        self.assertIn("Second condition", out)
        for dropped in (
            "### T1",
            "First condition",
            "## Codebase context",
            "## Plan review history",
            "## Implementation and verification log",
            "## Escalations",
        ):
            self.assertNotIn(dropped, out)
        self.assertEqual(self.plan.read_bytes(), before)

    def test_brief_prints_review_fix_entry_and_open_escalations(self):
        text = self.plan.read_text(encoding="utf-8").replace(
            "## Escalations\n\nNone.", "## Escalations\n\n- [ ] **E1 (T1):** blocked"
        )
        self.plan.write_text(text, encoding="utf-8")
        code, out, _ = self.run_gate("--brief", "R1")
        self.assertEqual(code, 0)
        self.assertIn("**E1 (T1):** blocked", out)
        self.assertIn("**R1** `src/a.ts` `symbol` — restore behaviour.", out)
        self.assertNotIn("### T1", out)

    def test_brief_rejects_unknown_item_without_changing_the_plan(self):
        before = self.plan.read_bytes()
        code, out, err = self.run_gate("--brief", "T9")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("BLOCKED: Unknown item T9", err)
        self.assertEqual(self.plan.read_bytes(), before)


class RemedyTests(GitPlanCase):
    """The final `REMEDY: <actor>: <text>` stderr line at the listed refusal sites."""

    PLAN_ARG = "specification/plans/plan.md"

    def setUp(self) -> None:
        super().setUp()
        old = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, old)

    def run_cli_at(self, *argv: str) -> tuple[int, str]:
        code, _, err = self.run_gate(*argv, plan=Path(self.PLAN_ARG))
        return code, err

    def set_status(self, status: str, *, old: str = "ready") -> None:
        text = self.plan.read_text(encoding="utf-8")
        self.plan.write_text(
            text.replace(f"**Status:** {old} |", f"**Status:** {status} |", 1), encoding="utf-8"
        )

    def tick_t1(self) -> None:
        text = self.plan.read_text(encoding="utf-8")
        text = text.replace("- [ ] First condition", "- [x] First condition").replace(
            "- **Progress:** [ ] Not started", "- **Progress:** [x] Complete", 1
        )
        self.plan.write_text(text, encoding="utf-8")

    def assert_remedy(self, err: str, actor: str, *fragments: str) -> None:
        lines = err.splitlines()
        self.assertTrue(lines[0].startswith("BLOCKED: "), err)
        self.assertTrue(lines[-1].startswith(f"REMEDY: {actor}: "), err)
        self.assertEqual(1, sum(l.startswith("REMEDY:") for l in lines), err)
        for fragment in fragments:
            self.assertIn(fragment, lines[-1])

    def test_p1_open_escalation_asks_for_a_decision(self):
        code, err = self.run_cli_at(
            "--escalate", "T1", "--reason", "conflict", "--question", "which?",
            "--evidence", "seen", "--agent", "claude", "--model", "Builder",
        )  # fmt: skip
        self.assertEqual(0, code, err)
        code, err = self.run_cli_at("--task", "T1")
        self.assertEqual(1, code)
        self.assert_remedy(err, "decision", "T1", self.PLAN_ARG)
        self.assertIn("T1 blocked by an open escalation", err.splitlines()[0])

    def test_p2_ineligible_status_names_the_next_skill(self):
        cases = (
            ("draft", "/create-plan"),
            ("ready-for-review", "/verify-plan"),
            ("archived", "closed"),
            ("implemented", "/verify-implementation"),
        )
        for status, expected in cases:
            # An implemented plan with an open review fix selects that fix when no task is named.
            for argv in (("--task", "T1"),) if status == "implemented" else ((), ("--task", "T1")):
                with self.subTest(status=status, argv=argv):
                    self.set_status(status)
                    code, err = self.run_cli_at(*argv)
                    self.assertEqual(1, code, err)
                    self.assert_remedy(err, "operator", expected, self.PLAN_ARG)
                    self.set_status("ready", old=status)

    def test_p2_check_complete_on_draft_prints_no_remedy(self):
        self.set_status("draft")
        code, err = self.run_cli_at("--check-complete")
        self.assertEqual(1, code)
        self.assertTrue(err.startswith("BLOCKED: "), err)
        self.assertNotIn("REMEDY:", err)

    def test_p3_and_p4_agent_remedy_selects_the_next_item(self):
        code, err = self.run_cli_at("--task", "T2")
        self.assertEqual(1, code)
        self.assertIn("unmet prerequisite", err.splitlines()[0])
        self.assert_remedy(
            err, "agent", f"`bun run plans:task {self.PLAN_ARG}`", "unless the requester named"
        )
        self.tick_t1()
        code, err = self.run_cli_at("--task", "T1")
        self.assertEqual(1, code)
        self.assertIn("already marked complete", err.splitlines()[0])
        self.assert_remedy(
            err, "agent", f"`bun run plans:task {self.PLAN_ARG}`", "unless the requester named"
        )

    def test_unlisted_refusal_prints_no_remedy(self):
        code, err = self.run_cli_at("--task", "T9")
        self.assertEqual(1, code)
        self.assertTrue(err.startswith("BLOCKED: Unknown task T9"), err)
        self.assertNotIn("REMEDY:", err)


if __name__ == "__main__":
    unittest.main()
