"""Exercise indexed transitions and durable recovery."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import plan_operations
import review_gate
from test_review_gate import fixture


class IndexedTransitionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.plan = self.root / "specification/plans/test.md"
        self.plan.parent.mkdir(parents=True)
        self.index = self.plan.parent / "README.md"
        self.plan.write_text(fixture())
        self.header = (
            "| Plan | Status | Authors | Reviewer | Description |\n"
            "| --- | --- | --- | --- | --- |\n"
        )
        self.row = "| [test.md](test.md) | draft | Author (Model) | — | Keeps \\| pipe |\n"
        self.other = "| [other.md](other.md) | draft | Author (Model) | — | Unrelated |\n"
        self.index.write_text(self.header + self.row + self.other)

    def submit(self, description=None):
        return review_gate.record(self.plan, "submit", "Author", "Model", "", description)

    def test_index_tracks_transitions_and_retries(self):
        self.submit()
        before = self.index.read_bytes()
        self.assertIn("NOOP", self.submit())
        self.assertEqual(self.index.read_bytes(), before)
        review_gate.record(self.plan, "request-changes", "Reviewer", "Model", "Fix it")
        self.assertIn(self.row, self.index.read_text())
        self.submit()
        review_gate.record(self.plan, "approve", "Reviewer", "Model", "Good")
        self.assertIn("| ready | Author (Model) | Reviewer (Model) |", self.index.read_text())
        review_gate.record(self.plan, "invalidate", None, None, "Needs work")
        self.assertIn(self.row, self.index.read_text())
        self.assertIn(self.other, self.index.read_text())

    def test_rewrite_keeps_ignore_directives_and_emits_compact_rows(self):
        start, end = "<!-- dprint-ignore-start -->\n", "<!-- dprint-ignore-end -->\n"
        self.index.write_text("Intro\n\n" + start + self.header + self.row + self.other + end)
        self.submit()
        text = self.index.read_text()
        self.assertTrue(text.startswith("Intro\n\n" + start + self.header))
        self.assertTrue(text.endswith(self.other + end))
        self.assertIn("| [test.md](test.md) | ready-for-review | Author (Model) | — |", text)
        for line in text.splitlines():
            if line.startswith("|"):
                self.assertNotIn("  |", line)

    def test_repository_index_rows_are_compact(self):
        index = Path(__file__).resolve().parents[3] / "specification/plans/README.md"
        text = index.read_text(encoding="utf-8")
        start = "<!-- dprint-ignore-start -->\n"
        end = "<!-- dprint-ignore-end -->"
        self.assertIn(start, text)
        table, closing_marker, _ = text.split(start, 1)[1].partition(end)
        self.assertEqual(closing_marker, end)
        lines = table.splitlines()
        self.assertEqual(lines[:2], self.header.splitlines())
        for line in lines:
            self.assertTrue(line.startswith("|"), line)
            self.assertNotIn("  |", line)

    def test_invalid_index_does_not_change_either_file(self):
        for suffix, error in (
            (self.row + self.row, "Duplicate"),
            (self.row.replace("| draft |", "| ready |"), "expected draft"),
            (self.other, "no row"),
        ):
            with self.subTest(error=error):
                before = self.plan.read_bytes()
                self.index.write_text(self.header + suffix)
                original = self.index.read_bytes()
                with self.assertRaisesRegex(ValueError, error):
                    self.submit()
                self.assertEqual(self.plan.read_bytes(), before)
                self.assertEqual(self.index.read_bytes(), original)
        self.submit("A new plan")
        self.assertIn("| A new plan |", self.index.read_text())
        self.assertIn(self.other, self.index.read_text())

    def test_review_retries_require_matching_index_without_writing(self):
        actions = (
            ("submit", "Author", ""),
            ("request-changes", "Reviewer", "Fix it"),
            ("submit", "Author", ""),
            ("approve", "Reviewer", "Good"),
            ("invalidate", None, "Revisit"),
        )
        for action, agent, summary in actions:
            args = (self.plan, action, agent, "Model" if agent else None, summary)
            review_gate.record(*args)
            plan = self.plan.read_bytes()
            current = self.index.read_text()
            row = next(line for line in current.splitlines(keepends=True) if "[test.md]" in line)
            self.assertIn("NOOP", review_gate.record(*args))
            self.assertEqual(self.plan.read_bytes(), plan)
            self.assertEqual(self.index.read_text(), current)
            cases = (
                (
                    row.replace(f"| {review_gate.metadata(plan.decode())['status']} |", "| stub |"),
                    "expected",
                ),
                ("", "no row"),
                (row + row, "Duplicate"),
                (row.replace("Author (Model)", "Other (Model)"), "authors or reviewer"),
            )
            for replacement, error in cases:
                with self.subTest(action=action, error=error):
                    changed = current.replace(row, replacement)
                    self.index.write_text(changed)
                    with self.assertRaisesRegex(ValueError, error):
                        review_gate.record(*args)
                    self.assertEqual(self.plan.read_bytes(), plan)
                    self.assertEqual(self.index.read_text(), changed)
            self.index.write_text(current)

    def test_write_failure_recovers_own_edit(self):
        before = self.plan.read_bytes()
        replace = plan_operations.replace

        def fail(path, expected, contents):
            if path == self.index:
                raise OSError("index write failed")
            replace(path, expected, contents)

        with patch.object(plan_operations, "replace", side_effect=fail):
            with self.assertRaisesRegex(OSError, "index write failed"):
                self.submit()
        self.assertEqual(self.plan.read_bytes(), before)
        self.assertIsNone(plan_operations.unfinished(self.root))
        self.submit()

    def test_recovery_keeps_unrelated_external_index_edit(self):
        before = self.plan.read_bytes()
        external = self.header + self.row + self.other.replace("Unrelated", "External")
        replace = plan_operations.replace

        def interleave(path, expected, contents):
            if path == self.index:
                self.index.write_text(external)
            replace(path, expected, contents)

        with patch.object(plan_operations, "replace", side_effect=interleave):
            with self.assertRaisesRegex(ValueError, "external edits.+README.md"):
                self.submit()
        self.assertEqual(self.plan.read_bytes(), before)
        self.assertEqual(self.index.read_text(), external)
        with self.assertRaisesRegex(ValueError, "retry: bun run plans:review submit"):
            plan_operations.assert_readable(self.root)
