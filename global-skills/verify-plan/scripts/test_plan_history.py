"""Exercise the plan history accessor and its sidecar contract."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import plan_history
import plan_operations
import plan_structure
import review_gate
from test_review_gate import fixture

MARKER = "## Implementation and verification log"


def split(text: str, stem: str = "test") -> tuple[str, str]:
    """Return the plan with a line-9 pointer and its sidecar text."""
    head, tail = text[: text.index(MARKER)], text[text.index(MARKER) :]
    lines = head.splitlines()
    plan = "\n".join(lines[:8] + [plan_history.pointer(stem), ""] + lines[8:]) + "\n"
    sidecar = f"# History: Example\n\n**Plan:** [../{stem}.md](../{stem}.md)\n\n{tail}"
    return plan, sidecar


class SidecarPathTests(unittest.TestCase):
    def setUp(self):
        self.plan_path = Path("specification/plans/test.md")
        self.plan, self.sidecar = split(fixture())

    def test_legacy_plan_has_no_sidecar(self):
        self.assertIsNone(plan_history.sidecar_path(self.plan_path, fixture()))

    def test_pointer_on_line_nine_resolves_the_sidecar(self):
        self.assertEqual(
            plan_history.sidecar_path(self.plan_path, self.plan),
            Path("specification/plans/history/test.md"),
        )

    def test_misplaced_malformed_or_unspaced_pointers_are_rejected(self):
        pointer = plan_history.pointer("test")
        cases = {
            "wrong line": self.plan.replace(pointer + "\n\n", "", 1).replace(
                "## Goal\n", "## Goal\n" + pointer + "\n\n", 1
            ),
            "two pointers": self.plan.replace("## Goal", pointer + "\n\n## Goal", 1),
            "wrong stem": self.plan.replace("history/test.md", "history/other.md"),
            "no blank line": self.plan.replace(pointer + "\n\n", pointer + "\n", 1),
            "bad link text": self.plan.replace("[history/test.md]", "[the history]", 1),
        }
        for name, text in cases.items():
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    plan_history.sidecar_path(self.plan_path, text)

    def test_text_that_merely_mentions_the_marker_is_not_a_pointer(self):
        text = fixture().replace("Goal.", "See `**History:** x` for detail.")
        self.assertIsNone(plan_history.sidecar_path(self.plan_path, text))

    def test_history_directory_is_not_a_plan_path(self):
        for path in (
            "specification/plans/history/test.md",
            "specification/plans/archive/history/test.md",
        ):
            with self.subTest(path):
                self.assertTrue(plan_operations.is_history_path(Path(path)))
                with self.assertRaisesRegex(ValueError, "is a plan history file; pass the plan"):
                    plan_operations.plan_root(Path(path))
        self.assertFalse(plan_operations.is_history_path(Path("specification/plans/test.md")))
        self.assertFalse(plan_operations.is_history_path(Path("/home/history/repo/plan.md")))


class SidecarContractTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.plan_path = self.root / "specification/plans/test.md"
        (self.plan_path.parent / "history").mkdir(parents=True)
        self.original = fixture()
        self.plan, self.sidecar = split(self.original)
        self.plan_path.write_text(self.plan)
        (self.plan_path.parent / "history/test.md").write_text(self.sidecar)

    def history(self, sidecar=None):
        if sidecar is not None:
            (self.plan_path.parent / "history/test.md").write_text(sidecar)
        return plan_history.load(self.plan_path, self.plan)

    def test_valid_sidecar_loads_and_validates(self):
        history = self.history()
        self.assertFalse(history.inline)
        self.assertEqual(plan_history.sidecar_errors(self.plan_path, self.plan, history), [])
        self.assertIn(
            "| When (UTC) | Task |",
            plan_history.section(history, "Implementation and verification log"),
        )

    def test_each_invalid_sidecar_fails_with_a_named_error(self):
        cases = {
            "back-link": (
                self.sidecar.replace("../test.md](../test.md)", "../other.md](../other.md)"),
                "back-link",
            ),
            "order": (
                self.sidecar.replace("## Plan review history", "## Temp")
                .replace("## Change log", "## Plan review history")
                .replace("## Temp", "## Change log"),
                "exactly these sections",
            ),
            "title": (self.sidecar.replace("# History:", "# Log:"), "must start with"),
        }
        for name, (sidecar, needle) in cases.items():
            with self.subTest(name):
                history = self.history(sidecar)
                errors = plan_history.sidecar_errors(self.plan_path, self.plan, history)
                self.assertTrue(any(needle in error for error in errors), errors)

    def test_history_section_duplicated_in_the_plan_fails(self):
        plan = (
            self.plan + "\n## Change log\n| When (UTC) | Change | Reason |\n| --- | --- | --- |\n"
        )
        errors = plan_history.sidecar_errors(self.plan_path, plan, self.history())
        self.assertTrue(any("Plan holds ## Change log" in error for error in errors), errors)

    def test_missing_sidecar_is_named(self):
        (self.plan_path.parent / "history/test.md").unlink()
        with self.assertRaisesRegex(ValueError, "history sidecar is missing"):
            plan_history.load(self.plan_path, self.plan)

    def test_pointer_leaves_structure_and_fingerprints_unchanged(self):
        self.assertEqual(review_gate.metadata(self.plan)["status"], "draft")
        self.assertEqual(
            plan_structure.section_span(self.plan, "Goal")[1]
            - plan_structure.section_span(self.plan, "Goal")[0],
            plan_structure.section_span(self.original, "Goal")[1]
            - plan_structure.section_span(self.original, "Goal")[0],
        )
        self.assertEqual(
            list(plan_structure.task_blocks(self.plan)),
            list(plan_structure.task_blocks(self.original)),
        )
        self.assertEqual(review_gate.fingerprint(self.plan), review_gate.fingerprint(self.original))
        self.assertEqual(
            review_gate.fingerprint_v2_link_targets(self.plan),
            review_gate.fingerprint_v2_link_targets(self.original),
        )

    def test_append_row_and_changes_join_plan_and_sidecar(self):
        history = self.history()
        text = plan_history.append_row(
            history.text,
            "Change log",
            "| When (UTC) | Change | Reason |",
            ["2026-11-29T00:00:00Z", "Edit", "Because"],
        )
        updated = plan_history.History(history.path, text, False, history.before)
        before = self.plan.encode()
        changes = plan_history.changes(self.plan_path, before, before + b"x", updated)
        self.assertEqual([c.path for c in changes], [self.plan_path, history.path])
        self.assertEqual(changes[1].before, history.before)
        self.assertIn("| Edit | Because |", changes[1].after.decode())
        inline = plan_history.History(None, self.original, True)
        self.assertEqual(len(plan_history.changes(self.plan_path, before, before, inline)), 1)


class TemplateTests(unittest.TestCase):
    def test_new_templates_form_a_valid_plan_and_sidecar_pair(self):
        assets = Path(__file__).resolve().parents[2] / "create-plan/assets"
        fill = lambda text: text.replace("<slug>", "test").replace("<Concise plan title>", "Title")
        plan = fill((assets / "plan-template.md").read_text())
        sidecar = fill((assets / "plan-history-template.md").read_text())
        path = Path("specification/plans/test.md")
        self.assertEqual(
            plan_history.sidecar_path(path, plan), Path("specification/plans/history/test.md")
        )
        history = plan_history.History(Path("specification/plans/history/test.md"), sidecar, False)
        self.assertEqual(plan_history.sidecar_errors(path, plan, history), [])
        self.assertEqual(
            review_gate.metadata(
                plan.replace("YYYY-MM-DDTHH:MM:SSZ", "2026-11-29T00:00:00Z").replace(
                    "<Actual agent> (<Actual model>)", "Agent (Model)"
                )
            )["status"],
            "draft",
        )


class SidecarLifecycleTests(unittest.TestCase):
    """Review transitions and hand-off checks against a Git repository with a sidecar plan."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        old = Path.cwd()
        os.chdir(directory.name)
        self.addCleanup(os.chdir, old)
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.plan = Path("specification/plans/test.md")
        self.sidecar = self.plan.parent / "history/test.md"
        self.index = self.plan.parent / "README.md"
        self.sidecar.parent.mkdir(parents=True)
        plan, sidecar = split(fixture())
        self.plan.write_text(plan)
        self.sidecar.write_text(sidecar)
        self.index.write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| [test.md](test.md) | draft | Author (Model) | — | fixture |\n"
        )
        Path(".gitignore").write_text("/.agent-workflow/\n")
        self.commit("base")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, title):
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "-m", title)
        return self.git("rev-parse", "HEAD")

    def decide(self, action, findings="Evidence"):
        review_gate.record(
            self.plan, action, "Reviewer", "Model", findings if action != "submit" else ""
        )
        return self.commit(action)

    def files(self):
        return [p.read_bytes() for p in (self.plan, self.sidecar, self.index)]

    def test_each_transition_updates_plan_sidecar_and_index(self):
        before = self.files()
        self.decide("submit")
        self.assertIn("| ready-for-review |", self.index.read_text())
        self.decide("approve", "Looks right")
        self.assertIn("| ready |", self.index.read_text())
        text = self.plan.read_text()
        self.assertNotIn("## Plan review history", text)
        self.assertIn("| approved | Looks right |", self.sidecar.read_text())
        self.assertIn(
            "VERIFIED", review_gate.check(review_gate.read(self.plan), require_ready=True)
        )
        self.decide("invalidate", "Needs work")
        self.assertIn("Invalidated approval", self.sidecar.read_text())
        self.assertIn("| draft |", self.index.read_text())
        self.decide("submit")
        self.decide("request-changes", "Fix it")
        self.assertIn("| changes-requested | Fix it |", self.sidecar.read_text())
        self.assertNotEqual(before[1], self.sidecar.read_bytes())
        self.assertEqual(self.plan.read_text().count(plan_history.POINTER_PREFIX), 1)

    def test_maintainer_amendment_appends_one_change_log_row(self):
        self.decide("submit")
        self.decide("approve")
        base_sidecar = self.sidecar.read_text()
        self.plan.write_text(self.plan.read_text().replace("Goal.", "Goal, clarified."))
        review_gate.amend(self.plan, "Maintainer", "Clarify wording")
        added = [
            l for l in self.sidecar.read_text().splitlines() if l not in base_sidecar.splitlines()
        ]
        self.assertEqual(len(added), 1)
        self.assertIn("Maintainer amendment", added[0])
        self.assertIn("Goal, clarified.", self.plan.read_text())

    def test_amendment_refuses_edited_sidecar_history(self):
        self.decide("submit")
        self.decide("approve")
        self.plan.write_text(self.plan.read_text().replace("Goal.", "Goal, clarified."))
        self.sidecar.write_text(self.sidecar.read_text().replace("approved", "approvedX"))
        before = self.files()
        with self.assertRaises(ValueError):
            review_gate.amend(self.plan, "Maintainer", "Clarify wording")
        self.assertEqual(before, self.files())

    def test_handoff_accepts_sidecar_decisions_and_rejects_tampering(self):
        start = self.git("rev-parse", "HEAD")
        submission = self.decide("submit")
        blob = lambda rev: self.git("rev-parse", f"{rev}:{self.plan}")
        receipt = review_gate.check_handoff(
            self.plan, "author", "main", start, blob(start), submission
        )
        self.assertEqual(receipt["outcome"], "author-submitted")
        approval = self.decide("approve")
        receipt = review_gate.check_handoff(
            self.plan, "reviewer", "main", submission, blob(submission), approval
        )
        self.assertEqual(receipt["outcome"], "review-approved")
        self.sidecar.write_text(self.sidecar.read_text() + "tamper\n")
        with self.assertRaisesRegex(ValueError, "Dirty plan or index"):
            review_gate.check_handoff(
                self.plan, "reviewer", "main", submission, blob(submission), approval
            )
        self.git("checkout", "--", str(self.sidecar))
        self.sidecar.write_text(self.sidecar.read_text() + "tamper\n")
        self.commit("sidecar-only edit")
        with self.assertRaisesRegex(ValueError, "one plan-touching commit"):
            review_gate.check_handoff(
                self.plan, "reviewer", "main", submission, blob(submission), approval
            )

    def test_independence_check_rejects_tampered_approval_row_in_sidecar_mode(self):
        scripts = Path(__file__).resolve().parents[2] / "create-plan" / "scripts"
        import sys

        sys.path.insert(0, str(scripts))
        self.addCleanup(sys.path.remove, str(scripts))
        import validate_plan

        self.decide("submit")
        self.decide("approve", "Looks right")
        review_gate.check(review_gate.read(self.plan), require_ready=True)
        inline = review_gate.read(self.plan).replace("| approved |", "| rejected |")
        with self.assertRaisesRegex(ValueError, "No matching approved independent-review record"):
            review_gate.check(inline, require_ready=True)
        for tamper in (
            lambda text: text.replace("| approved |", "| rejected |"),
            lambda text: "\n".join(l for l in text.splitlines() if "| approved |" not in l) + "\n",
        ):
            good = self.sidecar.read_text()
            self.sidecar.write_text(tamper(good))
            with self.assertRaisesRegex(
                ValueError, "No matching approved independent-review record"
            ):
                review_gate.check(review_gate.read(self.plan), require_ready=True)
            errors, _ = validate_plan.validate(self.plan)
            self.assertTrue(
                any("No matching approved independent-review record" in e for e in errors), errors
            )
            self.sidecar.write_text(good)

    def test_failure_after_first_write_leaves_files_unchanged(self):
        self.decide("submit")
        before = self.files()
        real = plan_operations.replace
        calls = {"count": 0}

        def failing(path, expected, contents):
            calls["count"] += 1
            if calls["count"] == 4:
                raise OSError("injected failure")
            return real(path, expected, contents)

        with patch.object(plan_operations, "replace", side_effect=failing):
            with self.assertRaises(OSError):
                review_gate.record(self.plan, "approve", "Reviewer", "Model", "Evidence")
        self.assertEqual(before, self.files())
        review_gate.record(self.plan, "approve", "Reviewer", "Model", "Evidence")
        self.assertIn("| ready |", self.index.read_text())


if __name__ == "__main__":
    unittest.main()
