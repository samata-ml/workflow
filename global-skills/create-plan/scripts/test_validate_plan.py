"""Validator tests against temporary repository fixtures."""

import os
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import validate_plan as validator
import plan_index
import review_gate
import reconcile_requests
import request_records

NOW = "2026-11-16T00:00:00Z"
TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "plan-template.md"


def plan():
    return f"""# Example

**Status:** draft | **Updated:** {NOW}
**Authors:** Author (Model) | **Created:** {NOW}
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal
Goal.
## Scope
Scope.
## Required reading
Read.
## Codebase context
Context.
## Technical decisions
Decision.
## Specification changes
- [ ] None
## Implementation tasks
### T1 — First
- **Depends on:** None
- **Risk:** routine
- **Likely files:** `a`
- **Must not touch:** None
- **Implementation:** Work.
- **Acceptance criteria:**
  - [ ] Done
- **Verification:** Check.
- **Progress:** [ ] Not started
### T2 — Second
- **Depends on:** T1
- **Risk:** needs care — reason
- **Likely files:** `b`
- **Must not touch:** None
- **Implementation:** Work.
- **Acceptance criteria:**
  - [ ] Done
- **Verification:** Check.
- **Progress:** [ ] Not started
## Verification and definition of done
- [ ] Done
## Risks and open questions
- **Blocking:** None
## Escalations
None.
## Review fixes
None.
## Implementation and verification log
| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| --- | --- | --- | --- |
| — | — | — | — |
## Plan review history
| Reviewed (UTC) | Agent (model) | Decision | Findings |
| --- | --- | --- | --- |
## Change log
| When (UTC) | Change | Reason |
| --- | --- | --- |
"""


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.temp.name)
        self.root = Path("specification/plans")
        self.root.mkdir(parents=True)
        self.path = self.root / "test.md"
        self.index("test.md", "draft")
        self.path.write_text(plan())

    def tearDown(self):
        os.chdir(self.old)
        self.temp.cleanup()

    def index(self, link, status):
        (self.root / "README.md").write_text(
            f"| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n| [test]({link}) | {status} | Author (Model) | — | test |\n"
        )

    def errors(self, text):
        self.path.write_text(text)
        return validator.validate(self.path)[0]

    def cli(self, text, expected, diagnostic=None):
        self.path.write_text(text)
        result = subprocess.run(
            [sys.executable, str(Path(validator.__file__).resolve()), str(self.path)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        if diagnostic:
            self.assertIn(diagnostic, result.stdout + result.stderr)

    def test_cli_positive(self):
        self.cli(plan(), 0, "PASS")

    def test_visual_reference_field_is_tool_neutral_and_free_text(self):
        fields = [
            line
            for line in TEMPLATE.read_text().splitlines()
            if line.startswith("- **Visual reference:**")
        ]
        self.assertEqual(len(fields), 1)
        self.assertIsNone(re.search(r"(?i)mockup|storybook|canvas|selector|register", fields[0]))
        for value in (
            "None",
            "`specification/mockups/ui-scaffold/02.html` — `css/sidebar.css` `.sidebar .step-link`; deviations: SEM-01",
            "`features-shell-app-sidebar--default` — approved Storybook canvas; deviations: none",
            "`draft — needs review`; deviations: none",
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    self.errors(plan().replace("Context.", "- **Visual reference:** " + value)),
                    [],
                )

    def test_canonical_archive_receipt_and_invalid_variants(self):
        archive = self.root / "archive"
        archive.mkdir()
        archived = archive / self.path.name
        archived.write_text(
            self.approved()
            .replace("**Status:** ready", "**Status:** archived")
            .replace(
                "**Implementation verified by:** — | **Implementation verified:** —",
                f"**Implementation verified by:** Closer (Model) | **Implementation verified:** {NOW}",
            )
        )
        self.index("archive/test.md", "archived")
        receipt = "<!-- plan-archive-receipt: 1 -->\n\n[Archived plan](archive/test.md)\n"
        self.path.write_text(receipt)
        errors, warnings = validator.validate(self.path)
        self.assertEqual(errors, [])
        self.assertIn("archive/test.md", warnings[0])
        root = Path.cwd()
        self.assertEqual(
            reconcile_requests.resolve_owner(root, "test", None), (root / archived, True)
        )
        request_records.validate_owners(["test"], root, allow_empty=False)
        with self.assertRaisesRegex(ValueError, "archive receipt.*archive/test.md"):
            review_gate.read(self.path)
        for bad in (
            receipt + "extra\n",
            receipt.replace("test.md", "other.md"),
            receipt.replace("\n", "\r\n"),
        ):
            self.path.write_text(bad)
            self.assertTrue(validator.validate(self.path)[0])
        self.path.write_text(receipt)
        self.index("test.md", "archived")
        self.assertTrue(validator.validate(self.path)[0])
        self.index("archive/test.md", "archived")
        result = subprocess.run(
            [sys.executable, str(Path(validator.__file__).resolve())],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Archive receipt points to", result.stdout)
        self.assertEqual(result.stdout.count("PASS specification/plans/archive/test.md"), 1)
        archived.unlink()
        self.assertTrue(validator.validate(self.path)[0])
        archived.symlink_to(self.path.resolve())
        self.assertTrue(validator.validate(self.path)[0])

    def sidecar_plan(self):
        text = plan()
        marker = "## Implementation and verification log"
        head, tail = text[: text.index(marker)], text[text.index(marker) :]
        lines = head.splitlines()
        pointer = "**History:** [history/test.md](history/test.md)"
        pointed = "\n".join(lines[:8] + [pointer, ""] + lines[8:]) + "\n"
        history = f"# History: Example\n\n**Plan:** [../test.md](../test.md)\n\n{tail}"
        return pointed, history

    def write_sidecar(self, history):
        (self.root / "history").mkdir(exist_ok=True)
        (self.root / "history/test.md").write_text(history)

    def test_sidecar_plan_validates_and_legacy_plan_is_unchanged(self):
        pointed, history = self.sidecar_plan()
        self.write_sidecar(history)
        self.assertEqual(self.errors(pointed), [])
        self.assertEqual(self.errors(plan()), [])
        self.cli(pointed, 0, "PASS")

    def test_sidecar_plan_failures_are_named(self):
        pointed, history = self.sidecar_plan()
        self.write_sidecar(history)
        marker = "## Implementation and verification log"
        cases = {
            "malformed pointer": (
                pointed.replace("[history/test.md]", "[log]"),
                history,
                "Malformed history pointer",
            ),
            "duplicated section": (
                pointed
                + "\n## Change log\n| When (UTC) | Change | Reason |\n| --- | --- | --- |\n",
                history,
                "belongs in the history sidecar",
            ),
            "section order": (
                pointed,
                history.replace("## Plan review history", "## Temp")
                .replace("## Change log", "## Plan review history")
                .replace("## Temp", "## Change log"),
                "exactly these sections",
            ),
            "back-link": (
                pointed,
                history.replace("../test.md](../test.md)", "../x.md](../x.md)"),
                "back-link",
            ),
        }
        for name, (plan_text, history_text, needle) in cases.items():
            with self.subTest(name):
                self.write_sidecar(history_text)
                errors = self.errors(plan_text)
                self.assertTrue(any(needle in error for error in errors), errors)
        self.assertIn(marker, history)
        (self.root / "history/test.md").unlink()
        self.assertTrue(any("sidecar is missing" in e for e in self.errors(pointed)))

    def test_history_file_is_refused_as_a_plan(self):
        pointed, history = self.sidecar_plan()
        self.write_sidecar(history)
        errors, _ = validator.validate(self.root / "history/test.md")
        self.assertEqual(
            errors, [f"{self.root / 'history/test.md'} is a plan history file; pass the plan"]
        )

    def test_cli_missing_index_row(self):
        self.index("other.md", "draft")
        self.cli(plan(), 1, "not listed")

    def test_cli_index_status_mismatch(self):
        self.index("test.md", "ready")
        self.cli(plan(), 1, "does not match")

    def test_cli_archived_outside_archive(self):
        text = (
            self.approved()
            .replace("**Status:** ready", "**Status:** archived")
            .replace(
                "**Implementation verified by:** — | **Implementation verified:** —",
                f"**Implementation verified by:** Closer (Model) | **Implementation verified:** {NOW}",
            )
        )
        self.index("test.md", "archived")
        self.cli(text, 1, "archive directory")

    def test_cli_non_archived_inside_archive(self):
        (self.root / "archive").mkdir()
        self.path = self.root / "archive/test.md"
        self.index("archive/test.md", "draft")
        self.cli(plan(), 1, "archive directory")

    def test_cli_stub_missing_risks(self):
        self.index("test.md", "stub")
        self.cli(
            plan()
            .replace("**Status:** draft", "**Status:** stub")
            .replace("## Risks and open questions", "## Missing"),
            1,
            "Stub plan missing",
        )

    def test_cli_duplicate_execution_ids_and_unknown_escalation(self):
        cases = (
            (plan().replace("### T2", "### T1"), r"Duplicate T1 at lines \d+ and \d+"),
            (
                plan().replace(
                    "## Review fixes\nNone.",
                    "## Review fixes\n"
                    "- [ ] **R1** `a` `f` — first. Test: first.\n"
                    "- [x] **R1** `a` `f` — second. Test: second.",
                ),
                r"Duplicate R1 at lines \d+ and \d+",
            ),
            (
                plan().replace(
                    "## Escalations\nNone.",
                    "## Escalations\n- [ ] **E2 (T1):** first\n- [x] **E2 (T2):** second",
                ),
                r"Duplicate E2 at lines \d+ and \d+",
            ),
            (
                plan().replace(
                    "## Escalations\nNone.", "## Escalations\n- [ ] **E1 (R9):** unknown"
                ),
                r"E1 at line \d+ references unknown item R9",
            ),
        )
        for text, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                self.assertRegex("\n".join(self.errors(text)), diagnostic)

    def test_cli_missing_tasks(self):
        self.cli(
            plan().replace("## Implementation tasks", "## Missing"), 1, "Missing required section"
        )

    def test_cli_duplicate_plan_wide_scope(self):
        text = plan().replace(
            "## Scope\n", "## Scope\n**Must not touch:** `one.md`\n**Must not touch:** `two.md`\n"
        )
        self.cli(text, 1, "Duplicate plan-wide")

    def test_cli_section_order(self):
        self.cli(
            plan().replace("## Goal\nGoal.\n## Scope\nScope.", "## Scope\nScope.\n## Goal\nGoal."),
            1,
            "Sections out of order",
        )

    def test_cli_missing_risk(self):
        self.cli(plan().replace("- **Risk:** routine\n", ""), 1, "missing '**Risk:**'")

    def test_cli_invalid_dependency(self):
        self.cli(
            plan().replace("**Depends on:** T1", "**Depends on:** T1 and T2"),
            1,
            "invalid Depends on",
        )

    def test_cli_self_dependency(self):
        self.cli(
            plan().replace("**Depends on:** None", "**Depends on:** T1"),
            1,
            "dependency must name an earlier task",
        )

    def test_cli_later_dependency(self):
        self.cli(
            plan().replace("**Depends on:** None", "**Depends on:** T2"),
            1,
            "dependency must name an earlier task",
        )

    def test_cli_unknown_dependency(self):
        self.cli(
            plan().replace("**Depends on:** T1", "**Depends on:** T9"),
            1,
            "dependency must name an earlier task",
        )

    def test_cli_prose_placeholder(self):
        self.cli(plan().replace("Goal.", "<Explicit change>"), 1, "template placeholders")

    def test_cli_timestamp_placeholder(self):
        self.cli(plan().replace(NOW, "YYYY-MM-DDTHH:MM:SSZ", 1), 1, "Unrecognised plan header")

    def test_cli_v1_header(self):
        self.cli(
            plan()
            .replace("# Example\n\n", "# Example\n")
            .replace("**Authors:**", "**Created by:**"),
            1,
            "v1 header",
        )

    def test_cli_malformed_escalation(self):
        self.cli(
            plan().replace("## Escalations\nNone.", "## Escalations\n- [ ] **E0 (T1):** bad"),
            1,
            "Malformed Escalations",
        )

    def test_cli_environment_escalation_example(self):
        doc = (
            Path(__file__).resolve().parents[2]
            / "implement"
            / "references"
            / "escalation-format.md"
        )
        lines = [l for l in doc.read_text().splitlines() if l.startswith("- [ ] **E1 (T1):**")]
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertIn("**Command:** `", line)
        self.assertIn("**Environment evidence:**", line)
        self.cli(plan().replace("## Escalations\nNone.", "## Escalations\n" + line), 0)
        split = line.replace("**Decision needed:**", "\n**Decision needed:**")
        self.cli(
            plan().replace("## Escalations\nNone.", "## Escalations\n" + split),
            1,
            "Malformed Escalations",
        )

    def test_cli_malformed_review_fix(self):
        self.cli(
            plan().replace("## Review fixes\nNone.", "## Review fixes\n- [ ] **R1** missing"),
            1,
            "Malformed Review fixes",
        )

    def test_cli_two_blocking_lines(self):
        self.cli(
            plan().replace("- **Blocking:** None", "- **Blocking:** None\n- **Blocking:** None"),
            1,
            "exactly one Blocking",
        )

    def test_cli_implemented_open_specification_change(self):
        text = self.approved().replace("**Status:** ready", "**Status:** implemented")
        self.index("test.md", "implemented")
        self.cli(text, 1, "unticked")

    def test_positive_optional_sections(self):
        self.assertEqual(validator.validate(self.path), ([], []))
        text = (
            plan()
            .replace("## Required reading\nRead.\n", "")
            .replace("## Specification changes\n- [ ] None\n", "")
        )
        self.assertEqual(self.errors(text), [])

    def test_stub_minimum(self):
        text = (
            plan().replace("**Status:** draft", "**Status:** stub").split("## Codebase context")[0]
            + "## Risks and open questions\nNone.\n"
        )
        self.index("test.md", "stub")
        self.assertEqual(self.errors(text), [])
        self.assertTrue(self.errors(text.replace("## Risks and open questions", "## Missing")))

    def test_index_and_location(self):
        self.index("other.md", "draft")
        self.assertTrue(validator.validate(self.path)[0])
        self.index("test.md", "ready")
        self.assertTrue(validator.validate(self.path)[0])
        archive = self.root / "archive"
        archive.mkdir()
        self.path.rename(archive / "test.md")
        self.path = archive / "test.md"
        self.index("archive/test.md", "draft")
        self.assertTrue(validator.validate(self.path)[0])

    def test_structural_negatives(self):
        cases = {
            "missing tasks": plan().replace("## Implementation tasks", "## Missing"),
            "order": plan().replace(
                "## Goal\nGoal.\n## Scope\nScope.", "## Scope\nScope.\n## Goal\nGoal."
            ),
            "missing risk": plan().replace("- **Risk:** routine\n", ""),
            "bad dependency": plan().replace("**Depends on:** T1", "**Depends on:** T1 and T2"),
            "self dependency": plan().replace("**Depends on:** None", "**Depends on:** T1"),
            "later dependency": plan().replace("**Depends on:** None", "**Depends on:** T2"),
            "unknown dependency": plan().replace("**Depends on:** T1", "**Depends on:** T9"),
            "placeholder": plan().replace("Goal.", "<Explicit change>"),
            "timestamp": plan().replace(NOW, "YYYY-MM-DDTHH:MM:SSZ", 1),
            "v1": plan()
            .replace("# Example\n\n", "# Example\n")
            .replace("**Authors:**", "**Created by:**"),
            "bad E": plan().replace(
                "## Escalations\nNone.", "## Escalations\n- [ ] **E0 (T1):** bad"
            ),
            "bad R": plan().replace(
                "## Review fixes\nNone.", "## Review fixes\n- [ ] **R1** missing"
            ),
            "two blocking": plan().replace(
                "- **Blocking:** None", "- **Blocking:** None\n- **Blocking:** None"
            ),
        }
        for label, value in cases.items():
            with self.subTest(label=label):
                self.assertTrue(self.errors(value))

    def test_inline_placeholder_ignored(self):
        self.assertEqual(self.errors(plan().replace("Goal.", "See `<plan-slug>`.")), [])

    def test_legacy_archive(self):
        archive = self.root / "archive"
        archive.mkdir()
        self.path.rename(archive / "test.md")
        self.path = archive / "test.md"
        self.index("archive/test.md", "archived")
        self.assertEqual(self.errors("# Legacy\n**Status:** archived | **Updated:** old\n"), [])

    def approved(self):
        review_gate.record(self.path, "submit", "Author", "Model", "")
        review_gate.record(self.path, "approve", "Reviewer", "Model", "reviewed")
        return self.path.read_text()

    def test_implemented_specification_change_must_be_complete(self):
        text = self.approved().replace("**Status:** ready", "**Status:** implemented")
        self.index("test.md", "implemented")
        self.assertTrue(any("unticked" in error for error in self.errors(text)))

    def test_v2_archive_requires_stamp_but_not_rehash(self):
        text = (
            self.approved()
            .replace("**Status:** ready", "**Status:** archived")
            .replace("Goal.", "Changed archived link.")
        )
        archive = self.root / "archive"
        archive.mkdir()
        self.path.rename(archive / "test.md")
        self.path = archive / "test.md"
        self.index("archive/test.md", "archived")
        self.assertTrue(self.errors(text))
        text = text.replace(
            "**Implementation verified by:** — | **Implementation verified:** —",
            f"**Implementation verified by:** Closer (Model) | **Implementation verified:** {NOW}",
        )
        self.assertEqual(self.errors(text), [])

    def test_archive_boundary_through_bun_wrappers(self):
        text = self.approved().replace("**Status:** ready", "**Status:** archived")
        archive = self.root / "archive"
        archive.mkdir()
        self.path.rename(archive / "test.md")
        self.path = archive / "test.md"
        self.index("archive/test.md", "archived")
        scripts = {
            "plans:check": f'python3 "{Path(validator.__file__).resolve()}"',
            "plans:review": f'python3 "{Path(review_gate.__file__).resolve()}"',
        }
        Path("package.json").write_text(json.dumps({"scripts": scripts}))
        cases = {
            "unstamped v2": (text, 1),
            "missing v2 stamp line": (
                text.replace(
                    "**Implementation verified by:** — | **Implementation verified:** —\n", ""
                ),
                1,
            ),
            "shifted v2": (text.replace("# Example\n\n", "# Example\n\n\n"), 1),
            "far shifted v2": (
                text.replace(
                    f"**Status:** archived | **Updated:** {NOW}\n",
                    f"**Status:** archived | **Updated:** {NOW}\n" + "\n" * 12,
                ),
                1,
            ),
            "missing author": (
                text.replace(f"**Authors:** Author (Model) | **Created:** {NOW}\n", ""),
                1,
            ),
            "legacy": ("# Legacy\n**Status:** archived | **Updated:** old\n", 0),
            "four-line legacy Authors": (
                text.replace("# Example\n\n", "# Example\n").replace(
                    "**Implementation verified by:** — | **Implementation verified:** —\n", ""
                ),
                0,
            ),
            "four-line legacy Created by": (
                text.replace("# Example\n\n", "# Example\n")
                .replace("**Authors:**", "**Created by:**")
                .replace(
                    "**Implementation verified by:** — | **Implementation verified:** —\n", ""
                ),
                0,
            ),
            "legacy-shaped v2 with stamp": (text.replace("# Example\n\n", "# Example\n"), 1),
            "invalid four-line Authors": (
                text.replace("# Example\n\n", "# Example\n")
                .replace("**Implementation verified by:** — | **Implementation verified:** —\n", "")
                .replace("**Verified hash:**", "**Malformed hash:**"),
                1,
            ),
        }
        for name, (value, expected) in cases.items():
            self.path.write_text(value)
            for command in (
                ["bun", "run", "plans:check", str(self.path)],
                ["bun", "run", "plans:review", "check", str(self.path)],
            ):
                with self.subTest(name=name, command=command):
                    result = subprocess.run(command, capture_output=True, text=True)
                    self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_archived_plan_outside_archive_rejected(self):
        text = self.approved().replace("**Status:** ready", "**Status:** archived")
        text = text.replace(
            "**Implementation verified by:** — | **Implementation verified:** —",
            f"**Implementation verified by:** Closer (Model) | **Implementation verified:** {NOW}",
        )
        self.index("test.md", "archived")
        self.assertTrue(any("directory" in error for error in self.errors(text)))

    def index_with_descriptions(self, *descriptions):
        header = "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"
        rows = "".join(
            f"| [p{n}](p{n}.md) | draft | Author (Model) | — | {text} |\n"
            for n, text in enumerate(descriptions)
        )
        (self.root / "README.md").write_text(header + rows)
        return plan_index.parse(header + rows)[1]

    def test_description_warnings_count_bytes_at_the_cap(self):
        rows = self.index_with_descriptions("a" * 250, "b" * 251, "é" * 126)
        self.assertEqual(len("é" * 126), 126)
        self.assertEqual(
            validator.description_warnings(rows),
            [
                "description for p1.md is 251 bytes (over 250)",
                "description for p2.md is 252 bytes (over 250)",
            ],
        )

    def test_description_warnings_empty_when_within_cap(self):
        self.assertEqual(
            validator.description_warnings(self.index_with_descriptions("short", "a" * 250)),
            [],
        )

    def test_full_index_run_warns_without_failing(self):
        self.index_with_descriptions("x" * 251)
        (self.root / "p0.md").write_text(plan())
        self.path.unlink()
        (self.root / "BACKLOG.md").write_text(
            "# Backlog\n\n<!-- backlog-format: 1 -->\n\n"
            + "".join(
                f"## {name}\n\n| Key | Summary | Sources | State |\n| --- | --- | --- | --- |\n\n"
                for name in ("Deferred", "Planned")
            )
        )
        result = subprocess.run(
            [sys.executable, str(Path(validator.__file__).resolve())],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "WARN specification/plans/README.md: description for p0.md is 251 bytes (over 250)",
            result.stdout,
        )


if __name__ == "__main__":
    unittest.main()
