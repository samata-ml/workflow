"""Exercise review provenance with isolated plan fixtures."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import review_gate as gate

NOW = "2026-11-16T09:00:00Z"


def fixture():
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
| A | B |
| :--- | ---: |
| C | D |

## Specification changes
- [ ] None

## Implementation tasks
### T1 — Work
- **Likely files:** `src/`, `tests/*.py`
- **Must not touch:** None
- [ ] Work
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


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.temp.name)
        self.path = Path("plan.md")
        self.path.write_text(fixture())

    def tearDown(self):
        os.chdir(self.old)
        self.temp.cleanup()

    def approve(self):
        gate.record(self.path, "submit", "Author", "Model", "")
        gate.record(self.path, "approve", "Reviewer", "Model", "Reviewed")

    def test_approve_rejects_malformed_scope_and_preserves_submission(self):
        self.path.write_text(fixture().replace("`src/`, `tests/*.py`", "source files"))
        gate.record(self.path, "submit", "Author", "Model", "")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "T1 Likely files is ambiguous"):
            gate.record(self.path, "approve", "Reviewer", "Model", "Reviewed")
        self.assertEqual(self.path.read_bytes(), before)

    def test_frozen_and_neutral_stamps(self):
        linked = fixture().replace("Read.", "Read [guide](old.md).")
        Path("old.md").write_text("# Old\n")
        frozen = "sha256:00ef188b6df3b0d4152f26a0ae50d5c0ec848440328c12dcea04e60b9f9b35eb"
        self.assertEqual(gate.fingerprint_v2_link_targets(linked), frozen)
        self.assertEqual(gate.fingerprint_v2_link_targets(fixture()), gate.fingerprint(fixture()))
        self.path.write_text(linked)
        self.approve()
        approved = self.path.read_text()
        self.assertIn("VERIFIED", gate.check(approved.replace("old.md", "new.md")))
        stamped = gate.substitute_metadata(approved, digest=frozen)
        self.assertIn("VERIFIED", gate.check(stamped))
        for status, remedy in (("ready", "re-review"), ("implemented", "maintainer")):
            with self.assertRaisesRegex(ValueError, remedy):
                gate.check(
                    gate.substitute_metadata(stamped, status=status).replace("old.md", "new.md")
                )
        self.assertEqual(self.path.read_text(), approved)
        self.path.write_text(stamped)
        gate.migrate(self.path, "Maintainer", "Model", None)
        self.assertEqual(gate.metadata(self.path.read_text())["digest"], gate.fingerprint(linked))

    def test_link_markup_visible_text_and_protected_definitions(self):
        def digest(words):
            return gate.fingerprint(fixture().replace("Read.", words))

        for link in (
            '[guide](old.md "Title")',
            "[guide][ref]\n\n[ref]: old.md",
            "[guide][]\n\n[guide]: old.md",
        ):
            self.assertEqual(
                digest("Before guide, after."),
                digest(
                    "Before " + link.split("\n")[0] + ", after." + link[len(link.split("\n")[0]) :]
                ),
            )
        for literal in (
            "![guide](old.md)",
            "\x60[guide](old.md)\x60",
            "~~~\n[guide](old.md)\n~~~",
            "![guide][ref]\n\n[ref]: old.md",
            "[ref]\n\n[ref]: old.md",
            "![guide][]\n\n[guide]: old.md",
            r"\[guide](old.md)",
            "![a [guide](old.md)](img)",
        ):
            self.assertNotEqual(
                digest(literal), digest(literal.replace("old.md", "new.md")), literal
            )
        self.assertNotEqual(digest("[guide](a)"), digest("[guides](a)"))
        self.assertNotEqual(digest("[Policy][required]"), digest("[Policy][optional]"))
        image = "![Guide][Graph  A]\n\n[Graph A]: old.md"
        self.assertNotEqual(digest(image), digest(image.replace("old.md", "new.md")))

    def test_hash_invariance(self):
        text = fixture()
        altered = (
            text.replace("- [ ]", "- [x]")
            .replace("[ ] Not started", "[x] Complete")
            .replace("| :--- | ---: |", "| :------ | -----: |")
            .replace("Scope.", "Scope.\n\n")
        )
        self.assertEqual(gate.fingerprint(text), gate.fingerprint(altered.replace("\n", "\r\n")))
        self.assertNotEqual(gate.fingerprint(text), gate.fingerprint(text.replace(":---", ":---:")))

    def test_excluded_sections_and_table_padding_do_not_change_hash(self):
        text = fixture()
        for section in (
            "Implementation and verification log",
            "Escalations",
            "Review fixes",
            "Plan review history",
            "Change log",
        ):
            with self.subTest(section=section):
                changed = text.replace(
                    f"## {section}\n", f"## {section}\nNew independent evidence.\n", 1
                )
                self.assertNotEqual(changed, text)
                self.assertEqual(gate.fingerprint(text), gate.fingerprint(changed))
        repadded = (
            text.replace("| A | B |", "|   A    |    B   |")
            .replace("| C | D |", "| C   |    D |")
            .replace("| :--- | ---: |", "|  :---  |  ---:   |")
        )
        self.assertNotEqual(repadded, text)
        self.assertEqual(gate.fingerprint(text), gate.fingerprint(repadded))

    def test_hash_sensitivity(self):
        text = fixture()
        for old in (
            "# Example",
            "Goal.",
            "Scope.",
            "Read.",
            "Context.",
            "| C | D |",
            "- [ ] None",
            "- [ ] Work",
            "- [ ] Done",
            "**Blocking:** None",
        ):
            with self.subTest(old=old):
                self.assertNotEqual(
                    gate.fingerprint(text), gate.fingerprint(text.replace(old, old + " changed", 1))
                )
        self.assertNotEqual(
            gate.fingerprint(text),
            gate.fingerprint(text.replace("## Required reading\nRead.\n\n", "")),
        )

    def test_headers(self):
        text = fixture()
        cases = (
            text.replace("# Example\n\n", "# Example\n"),
            text.replace("# Example\n\n", "# Example\n\n\n"),
            text.replace(
                "**Implementation verified by:** — | **Implementation verified:** —\n", ""
            ),
            text.replace("Author (Model)", "Author"),
            text.replace(NOW, "2026-99-99T00:00:00Z", 1),
            text.replace("Status:** draft", "Status:** mystery"),
        )
        for value in cases:
            with self.subTest(value=value[:80]), self.assertRaises(ValueError):
                gate.metadata(value)

    def test_submit(self):
        for val in ("None — but X", "None\n- **Blocking:** None", ""):
            self.path.write_text(
                fixture().replace("- **Blocking:** None", "- **Blocking:** " + val if val else "")
            )
            with self.assertRaises(ValueError):
                gate.record(self.path, "submit", "Author", "Model", "")
        self.path.write_text(fixture())
        gate.record(self.path, "submit", "Other", "Model", "")
        self.assertEqual(
            gate.metadata(self.path.read_text())["authors"], ["Author (Model)", "Other (Model)"]
        )

    def test_approval_independence_and_hash(self):
        with self.assertRaises(ValueError):
            gate.record(self.path, "approve", "Reviewer", "Model", "x")
        gate.record(self.path, "submit", "Author", "Model", "")
        with self.assertRaises(ValueError):
            gate.record(self.path, "approve", "author", "Model", "   ")
        gate.record(self.path, "approve", "author", "Model", "x")
        gate.check(self.path.read_text(), require_ready=True)
        self.assertIn("| author (Model) | approved | x |", self.path.read_text())
        with self.assertRaises(ValueError):
            gate.check(self.path.read_text().replace("Goal.", "Modified."), require_ready=True)

    def test_invalidation(self):
        before = self.path.read_text()
        self.assertIn("NOOP", gate.record(self.path, "invalidate", None, None, "reason"))
        self.assertEqual(before, self.path.read_text())
        self.approve()
        gate.record(self.path, "invalidate", None, None, "reason")
        self.assertEqual(gate.metadata(self.path.read_text())["status"], "draft")

    def test_approval_refuses_duplicate_plan_wide_scope(self):
        text = fixture().replace(
            "## Scope\n", "## Scope\n**Must not touch:** `one.md`\n**Must not touch:** `two.md`\n"
        )
        self.path.write_text(text)
        gate.record(self.path, "submit", "Author", "Model", "")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Duplicate plan-wide"):
            gate.record(self.path, "approve", "Reviewer", "Model", "reviewed")
        self.assertEqual(self.path.read_bytes(), before)

    def test_migrate_legacy_ready(self):
        self.approve()
        text = self.path.read_text()
        self.path.write_text(gate.substitute_metadata(text, digest=gate.fingerprint_legacy(text)))
        gate.migrate(self.path, "Migrator", "Model", None)
        gate.check(self.path.read_text(), require_ready=True)
        self.assertIn("migrated", self.path.read_text())
        with self.assertRaises(ValueError):
            gate.migrate(self.path, "Migrator", "Model", None)

    def test_migrate_mismatch(self):
        self.approve()
        self.path.write_text(
            gate.substitute_metadata(self.path.read_text(), digest="sha256:" + "0" * 64)
        )
        gate.migrate(self.path, "Migrator", "Model", None)
        self.assertEqual(gate.metadata(self.path.read_text())["status"], "draft")

    def test_v1_migration(self):
        self.path.write_text(
            fixture()
            .replace("# Example\n\n", "# Example\n")
            .replace("**Authors:**", "**Created by:**")
            .replace("**Implementation verified by:** — | **Implementation verified:** —\n", "")
        )
        with self.assertRaises(ValueError):
            gate.record(self.path, "submit", "Author", "Model", "")
        gate.migrate(self.path, None, None, None)
        self.assertEqual(gate.metadata(self.path.read_text())["version"], 2)

    def test_request_changes_both_sources(self):
        for submit_first in (False, True):
            self.path.write_text(fixture())
            if submit_first:
                gate.record(self.path, "submit", "Author", "Model", "")
            with self.assertRaises(ValueError):
                gate.record(self.path, "request-changes", "AUTHOR", "Model", "")
            gate.record(self.path, "request-changes", "AUTHOR", "Other", "issue")
            meta = gate.metadata(self.path.read_text())
            self.assertEqual(
                (meta["status"], meta["decision"], meta["digest"]),
                ("draft", "changes-requested", "—"),
            )
            self.assertIn("| AUTHOR (Other) | changes-requested | issue |", self.path.read_text())

    def test_require_ready_and_last_history(self):
        with self.assertRaises(ValueError):
            gate.check(fixture(), require_ready=True)
        self.approve()
        text = self.path.read_text()
        gate.check(text.replace("**Status:** ready", "**Status:** implemented"), require_ready=True)
        with self.assertRaises(ValueError):
            gate.check(
                gate.append_history(text, "Other (Model)", "approved", "x", NOW), require_ready=True
            )

    def test_archived_stamp(self):
        self.approve()
        text = self.path.read_text().replace("**Status:** ready", "**Status:** archived")
        with self.assertRaises(ValueError):
            gate.check(text)
        text = text.replace(
            "**Implementation verified by:** — | **Implementation verified:** —",
            f"**Implementation verified by:** Closer (Model) | **Implementation verified:** {NOW}",
        )
        gate.check(text.replace("Goal.", "Changed link."))

    def test_invalidate_ready_for_review_and_implemented_refusal(self):
        gate.record(self.path, "submit", "Author", "Model", "")
        gate.record(self.path, "invalidate", None, None, "change")
        self.assertEqual(gate.metadata(self.path.read_text())["status"], "draft")
        self.approve()
        self.path.write_text(
            self.path.read_text().replace("**Status:** ready", "**Status:** implemented")
        )
        with self.assertRaises(ValueError):
            gate.record(self.path, "invalidate", None, None, "change")

    def test_history_evidence_refuses_relative_markdown_links(self):
        # Reproduces samata-ml v1-docs-integrity: a quoted badge example in the
        # findings became a review row that closure later rejected as a link.
        quoted = "Badge example [![i](a.svg)][r] is unresolved"
        gate.record(self.path, "submit", "Author", "Model", "")
        before = self.path.read_bytes()
        for action in ("request-changes", "approve"):
            with self.assertRaisesRegex(ValueError, r"link syntax outside code spans.*a\.svg"):
                gate.record(self.path, action, "Reviewer", "Model", quoted)
            self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, r"--reason .*link syntax"):
            gate.record(self.path, "invalidate", None, None, "see [notes](notes.md)")
        self.assertEqual(self.path.read_bytes(), before)
        Path("notes.md").write_text("# Notes\n")
        with self.assertRaisesRegex(ValueError, "link syntax"):
            gate.record(self.path, "request-changes", "Reviewer", "Model", "see [n](notes.md)")
        literal = "Badge example `[![i](a.svg)][r]`, see [issue](https://example.org/1)"
        gate.record(self.path, "request-changes", "Reviewer", "Model", literal)
        self.assertIn("| changes-requested | " + literal + " |", self.path.read_text())

    def test_submit_and_approve_refuse_unresolved_plan_links(self):
        # A link quoted as text to paste elsewhere resolves against specification/plans/.
        quoted = "Add [data-ingestion.md](data-ingestion.md) to docs/README.md."
        broken = fixture().replace("Context.", quoted)
        self.path.write_text(broken)
        with self.assertRaisesRegex(ValueError, r"unresolved link data-ingestion\.md"):
            gate.record(self.path, "submit", "Author", "Model", "")
        self.assertEqual(self.path.read_text(), broken)
        self.path.write_text(fixture())
        gate.record(self.path, "submit", "Author", "Model", "")
        submitted = self.path.read_text().replace("Context.", quoted)
        self.path.write_text(submitted)
        with self.assertRaisesRegex(ValueError, r"unresolved link data-ingestion\.md"):
            gate.record(self.path, "approve", "Reviewer", "Model", "Reviewed")
        self.assertEqual(self.path.read_text(), submitted)
        # Literal text, external links, fragments and existing targets are accepted.
        Path("guide.md").write_text("# Guide\n")
        self.path.write_text(
            fixture().replace(
                "Context.",
                "Add `[data-ingestion.md](data-ingestion.md)`; read [guide](guide.md#part), "
                "[site](https://example.org) and [goal](#goal).\n\n"
                "```md\n[data-ingestion.md](data-ingestion.md)\n```",
            )
        )
        self.approve()
        self.assertEqual(gate.metadata(self.path.read_text())["status"], "ready")

    def test_added_optional_section_changes_hash(self):
        text = fixture().replace("## Specification changes\n- [ ] None\n\n", "")
        self.assertNotEqual(gate.fingerprint(text), gate.fingerprint(fixture()))

    def test_header_swapped_and_partial_stamp_refused(self):
        text = fixture().replace(
            f"**Status:** draft | **Updated:** {NOW}\n**Authors:** Author (Model) | **Created:** {NOW}",
            f"**Authors:** Author (Model) | **Created:** {NOW}\n**Status:** draft | **Updated:** {NOW}",
        )
        with self.assertRaises(ValueError):
            gate.metadata(text)
        with self.assertRaises(ValueError):
            gate.check(
                fixture().replace(
                    "**Implementation verified by:** —",
                    "**Implementation verified by:** Closer (Model)",
                )
            )

    def test_history_insert_before_following_prose(self):
        text = fixture().replace("## Change log", "Note after table.\n\n## Change log")
        result = gate.append_history(text, "Reviewer (Model)", "approved", "A | B", NOW)
        self.assertLess(result.index("A \\| B"), result.index("Note after table."))

    def test_history_insert_with_inline_heading_reference(self):
        text = fixture().replace("Goal.", "Goal. Rows go under `## Plan review history` below.", 1)
        self.path.write_text(text)
        gate.record(self.path, "submit", "Author", "Model", "")
        gate.record(self.path, "request-changes", "Reviewer", "Model", "Fix | it")
        result = self.path.read_text()
        self.assertIn("Goal. Rows go under `## Plan review history` below.\n\n## Scope", result)
        self.assertEqual(result.count("changes-requested | Fix \\| it |"), 1)
        self.assertLess(result.index("Fix \\| it"), result.index("## Change log"))
        self.assertGreater(result.index("Fix \\| it"), result.index("\n## Plan review history"))
        gate.check(result)

    def test_v1_ready_migration_and_hash_preserves_review(self):
        self.approve()
        text = self.path.read_text()
        text = gate.substitute_metadata(text, digest=gate.fingerprint_legacy(text))
        text = (
            text.replace("# Example\n\n", "# Example\n")
            .replace("**Authors:**", "**Created by:**")
            .replace("**Implementation verified by:** — | **Implementation verified:** —\n", "")
        )
        old_sections = gate.sections(text)
        self.path.write_text(text)
        gate.migrate(self.path, "Migrator", "Model", None)
        migrated = self.path.read_text()
        self.assertEqual(gate.metadata(migrated)["verifier"], "Reviewer (Model)")
        gate.check(migrated, require_ready=True)
        for section in gate.NORMATIVE:
            self.assertEqual(old_sections[section], gate.sections(migrated)[section])

    def test_v1_migration_adds_log_identity_column(self):
        text = (
            fixture()
            .replace("# Example\n\n", "# Example\n")
            .replace("**Authors:**", "**Created by:**")
            .replace("**Implementation verified by:** — | **Implementation verified:** —\n", "")
        )
        text = text.replace(
            "| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |\n| --- | --- | --- | --- |\n| — | — | — | — |",
            "| When (UTC) | Task | Outcome / commands / evidence |\n| --- | --- | --- |\n| — | — | none |",
        )
        self.path.write_text(text)
        gate.migrate(self.path, None, None, None)
        self.assertIn("| — | — | — | none |", self.path.read_text())


class IdentityTests(unittest.TestCase):
    """Canonical identity resolution shared by every identity-bearing command."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.temp.name)
        self.path = Path("plan.md")
        self.path.write_text(fixture().replace("Author (Model)", "Claude Code (Opus)"))

    def tearDown(self):
        os.chdir(self.old)
        self.temp.cleanup()

    def run_cli(self, *argv, env=None):
        """Run main() with AGENT_* removed from the process environment unless supplied."""
        clean = {k: v for k, v in os.environ.items() if k not in {"AGENT_NAME", "AGENT_MODEL"}}
        clean.update(env or {})
        err = io.StringIO()
        with (
            patch.dict(os.environ, clean, clear=True),
            patch.object(sys, "argv", ["review_gate", *argv]),
        ):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                return gate.main(), err.getvalue()

    def test_aliases_resolve_to_canonical_products(self):
        cases = {
            "claude": "Claude Code",
            "Claude-Code": "Claude Code",
            " CLAUDE   code ": "Claude Code",
            "antigravity": "Google Antigravity",
            "Google Antigravity": "Google Antigravity",
            "GEMINI": "Google Antigravity",
            "codex": "Codex",
            "OpenAI Codex": "Codex",
            "chatgpt": "Codex",
        }
        for alias, expected in cases.items():
            with self.subTest(alias=alias):
                self.assertEqual(
                    gate.resolve_identity(alias, " Model-1 ", {}), (expected, "Model-1")
                )
        self.assertEqual(
            gate.resolve_identity("  Brand New Agent ", "Odd Model", {}),
            ("Brand New Agent", "Odd Model"),
        )

    def test_flags_env_and_precedence(self):
        env = {"AGENT_NAME": "chatgpt", "AGENT_MODEL": "Env Model"}
        self.assertEqual(
            gate.resolve_identity("claude", "Flag Model", env), ("Claude Code", "Flag Model")
        )
        self.assertEqual(gate.resolve_identity(None, None, env), ("Codex", "Env Model"))
        self.assertEqual(gate.resolve_identity("claude", None, env), ("Claude Code", "Env Model"))
        self.assertEqual(gate.resolve_identity(None, "Flag Model", env), ("Codex", "Flag Model"))
        with patch.dict(os.environ, {"AGENT_NAME": "gemini", "AGENT_MODEL": "Process"}):
            self.assertEqual(gate.resolve_identity(None, None), ("Google Antigravity", "Process"))

    def test_missing_empty_and_invalid_values_fail(self):
        env = {"AGENT_NAME": "codex", "AGENT_MODEL": "Model"}
        bad = [
            (None, None, {}),
            ("codex", None, {}),
            (None, "Model", {}),
            ("", "Model", env),
            ("codex", "   ", env),
            ("codex\nx", "Model", env),
            ("a,b", "Model", env),
            ("a (b)", "Model", env),
            ("codex", "M)", env),
            (None, None, {"AGENT_NAME": "", "AGENT_MODEL": "Model"}),
            (None, None, {"AGENT_NAME": "codex", "AGENT_MODEL": "a,b"}),
        ]
        for agent, model, source in bad:
            with self.subTest(agent=agent, model=model, env=source), self.assertRaises(ValueError):
                gate.resolve_identity(agent, model, source)

    def test_stored_and_supplied_identities_compare_equal(self):
        self.assertEqual(gate.agent_name("claude-code (Opus)"), gate.agent_name("Claude (Other)"))
        self.assertEqual(
            gate.identity_key("Antigravity (Gemini X)"),
            gate.identity_key("google antigravity (gemini x)"),
        )
        self.assertNotEqual(gate.identity_key("Codex (A)"), gate.identity_key("Codex (B)"))
        self.assertEqual(gate.agent_name("Unknown Tool (m)"), "unknown tool")
        self.assertEqual(gate.author_agents("claude (A), ChatGPT (B)"), {"claude code", "codex"})

    def test_author_aliases_can_approve_and_request_changes(self):
        for alias in ("claude", "claude-code", "Claude Code"):
            self.path.write_text(fixture().replace("Author (Model)", "Claude Code (Opus)"))
            self.assertEqual(
                self.run_cli("submit", "plan.md", "--agent", "Codex", "--model", "M")[0], 0
            )
            code, err = self.run_cli(
                "request-changes",
                "plan.md",
                "--agent",
                alias,
                "--model",
                "Other",
                "--summary",
                "revise",
            )
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(gate.metadata(self.path.read_text())["status"], "draft")
            self.assertEqual(
                self.run_cli("submit", "plan.md", "--agent", "Codex", "--model", "M")[0], 0
            )
            code, err = self.run_cli(
                "approve", "plan.md", "--agent", alias, "--model", "Opus", "--summary", "ok"
            )
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(gate.metadata(self.path.read_text())["verifier"], "Claude Code (Opus)")
            self.assertIn("| Claude Code (Opus) | approved | ok |", self.path.read_text())
            self.assertEqual(self.run_cli("check", "plan.md", "--require-ready")[0], 0)

    def test_historical_alias_authors_allow_canonical_reviewer(self):
        self.path.write_text(fixture().replace("Author (Model)", "claude (Old)"))
        gate.record(self.path, "submit", "Codex", "M", "")
        gate.record(self.path, "approve", "Claude Code", "New", "ok")
        self.assertIn("**Authors:** claude (Old), Codex (M)", self.path.read_text())
        self.assertIn("VERIFIED ready", gate.check(self.path.read_text(), require_ready=True))
        self.assertIn("| Claude Code (New) | approved | ok |", self.path.read_text())

    def test_check_and_migrate_accept_verifier_among_authors(self):
        self.path.write_text(fixture().replace("Author (Model)", "claude (Old)"))
        gate.record(self.path, "submit", "Codex", "M", "")
        gate.record(self.path, "approve", "Claude Code", "Old", "approved")
        text = self.path.read_text()
        self.assertIn("VERIFIED ready", gate.check(text, require_ready=True))
        legacy_ready = gate.substitute_metadata(text, digest=gate.fingerprint_legacy(text))
        v1_legacy = (
            legacy_ready.replace("# Example\n\n", "# Example\n")
            .replace("**Authors:**", "**Created by:**")
            .replace("**Implementation verified by:** — | **Implementation verified:** —\n", "")
        )
        self.path.write_text(v1_legacy)
        gate.migrate(self.path, "Claude", "Old", None)
        migrated = self.path.read_text()
        self.assertEqual(gate.metadata(migrated)["status"], "ready")
        self.assertIn("VERIFIED ready", gate.check(migrated, require_ready=True))
        self.assertIn("Rehashed under fingerprint v2 by Claude Code (Old)", migrated)

    def test_submit_flags_env_and_combination(self):
        for argv, env, expected in (
            (("--agent", "chatgpt", "--model", "Flag"), {}, "Codex (Flag)"),
            ((), {"AGENT_NAME": "openai codex", "AGENT_MODEL": "Env"}, "Codex (Env)"),
            (
                ("--agent", "codex", "--model", "Flag"),
                {"AGENT_NAME": "gemini", "AGENT_MODEL": "Env"},
                "Codex (Flag)",
            ),
            (
                ("--model", "Flag"),
                {"AGENT_NAME": "gemini", "AGENT_MODEL": "Env"},
                "Google Antigravity (Flag)",
            ),
        ):
            with self.subTest(argv=argv, env=env):
                self.path.write_text(fixture().replace("Author (Model)", "Claude Code (Opus)"))
                code, err = self.run_cli("submit", "plan.md", *argv, env=env)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(
                    gate.metadata(self.path.read_text())["authors"],
                    ["Claude Code (Opus)", expected],
                )

    def test_submit_does_not_duplicate_product_and_keeps_history(self):
        self.path.write_text(
            fixture().replace("Author (Model)", "claude-code (Old), Unknown Tool (x)")
        )
        gate.record(self.path, "submit", "CLAUDE", "New", "")
        self.assertEqual(
            gate.metadata(self.path.read_text())["authors"],
            ["claude-code (Old)", "Unknown Tool (x)"],
        )
        self.path.write_text(
            self.path.read_text().replace("**Status:** ready-for-review", "**Status:** draft")
        )
        gate.record(self.path, "submit", "Fresh Agent", "v1", "")
        self.assertEqual(gate.metadata(self.path.read_text())["authors"][-1], "Fresh Agent (v1)")

    def test_approve_and_request_changes_accept_env(self):
        env = {"AGENT_NAME": "antigravity", "AGENT_MODEL": "EnvModel"}
        gate.record(self.path, "submit", "Codex", "M", "")
        self.assertEqual(
            self.run_cli("request-changes", "plan.md", "--summary", "fix", env=env)[0], 0
        )
        self.assertEqual(gate.metadata(self.path.read_text())["status"], "draft")
        gate.record(self.path, "submit", "Codex", "M", "")
        self.assertEqual(
            self.run_cli("approve", "plan.md", "--model", "Flag", "--summary", "ok", env=env)[0], 0
        )
        self.assertEqual(
            gate.metadata(self.path.read_text())["verifier"], "Google Antigravity (Flag)"
        )

    def test_missing_empty_invalid_identity_leaves_files_unchanged(self):
        gate.record(self.path, "submit", "Codex", "M", "")
        for action, extra in (
            ("submit", ()),
            ("approve", ("--summary", "ok")),
            ("request-changes", ("--summary", "ok")),
        ):
            for argv, env in (
                ((), {}),
                (("--agent", "gemini"), {}),
                (("--agent", "", "--model", "M"), {}),
                (("--agent", "gemini", "--model", "  "), {}),
                (("--agent", "a,b", "--model", "M"), {}),
                (("--agent", "gemini", "--model", "M (x)"), {}),
                ((), {"AGENT_NAME": "gemini", "AGENT_MODEL": ""}),
            ):
                before = self.path.read_bytes()
                with self.subTest(action=action, argv=argv, env=env):
                    code, err = self.run_cli(action, "plan.md", *argv, *extra, env=env)
                    self.assertEqual(code, 1)
                    self.assertTrue(err.startswith("BLOCKED:"))
                    self.assertEqual(before, self.path.read_bytes())

    def test_migrate_ready_uses_resolution_and_flags_win(self):
        gate.record(self.path, "submit", "Codex", "M", "")
        gate.record(self.path, "approve", "Antigravity", "G", "ok")
        text = self.path.read_text()
        legacy = gate.substitute_metadata(text, digest=gate.fingerprint_legacy(text))
        env = {"AGENT_NAME": "claude", "AGENT_MODEL": "EnvModel"}
        for argv, expected in (
            ((), "Claude Code (EnvModel)"),
            (("--agent", "chatgpt", "--model", "Flag"), "Codex (Flag)"),
        ):
            with self.subTest(argv=argv):
                self.path.write_text(legacy)
                self.assertEqual(self.run_cli("migrate", "plan.md", *argv, env=env)[0], 0)
                self.assertIn(f"Rehashed under fingerprint v2 by {expected}", self.path.read_text())
        self.path.write_text(legacy)
        before = self.path.read_bytes()
        code, err = self.run_cli("migrate", "plan.md")
        self.assertEqual(code, 1)
        self.assertEqual(before, self.path.read_bytes())

    def test_identity_free_commands_need_no_identity_and_do_not_write(self):
        gate.record(self.path, "submit", "Codex", "M", "")
        gate.record(self.path, "approve", "Antigravity", "G", "ok")
        before = self.path.read_bytes()
        digest = gate.metadata(self.path.read_text())["digest"]
        self.assertEqual(self.run_cli("check", "plan.md", "--require-ready")[0], 0)
        self.assertEqual(self.run_cli("fingerprint", "plan.md")[0], 0)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(digest, gate.fingerprint(self.path.read_text()))


class RevisionTests(unittest.TestCase):
    """check/fingerprint --rev read committed bytes from Git."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.temp.name)
        self.path = "plan.md"
        self.long = "Long " + "word " * 2000
        text = fixture().replace("Goal.", self.long, 1).replace("\n", "\r\n")
        Path(self.path).write_bytes(text.encode("utf-8"))
        self.git("init", "-q")
        self.git("add", self.path)
        self.git("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "x")
        self.rev = self.git("rev-parse", "HEAD").strip()

    def tearDown(self):
        os.chdir(self.old)
        self.temp.cleanup()

    def git(self, *argv):
        import subprocess

        return subprocess.run(["git", *argv], check=True, capture_output=True, text=True).stdout

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["review_gate.py", *argv]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = gate.main()
        return code, out.getvalue().strip(), err.getvalue().strip()

    def test_rev_matches_file_form_and_ignores_working_tree(self):
        file_fp = self.run_main("fingerprint", self.path)
        self.assertEqual(file_fp[0], 0)
        Path(self.path).write_text("changed\n")
        self.assertEqual(self.run_main("fingerprint", self.path, "--rev", self.rev), file_fp)
        code, out, _ = self.run_main("check", self.path, "--rev", self.rev)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("DRAFT"))
        self.assertEqual(
            self.run_main("check", self.path, "--rev", self.rev, "--require-ready")[0], 1
        )

    def assert_blocked(self, *argv, needle):
        before = self.git("status", "--porcelain")
        code, out, err = self.run_main(*argv)
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("BLOCKED: "), err)
        self.assertIn(needle, err)
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_rev_failures_are_blocked(self):
        self.assert_blocked("check", self.path, "--rev", "nosuchrev", needle="nosuchrev:plan.md")
        self.assert_blocked("fingerprint", self.path, "--rev=-x", needle="-x:plan.md")
        self.assert_blocked(
            "check", "missing.md", "--rev", self.rev, needle=f"{self.rev}:missing.md"
        )
        self.assert_blocked("check", "/etc/passwd", "--rev", self.rev, needle="/etc/passwd")
        self.assert_blocked("check", "a/../plan.md", "--rev", self.rev, needle="a/../plan.md")
        self.assert_blocked("check", "", "--rev", self.rev, needle=self.rev)

    def test_rev_leading_dash_does_not_invoke_git(self):
        with patch.object(gate.subprocess, "run", side_effect=AssertionError("git called")):
            code, _, err = self.run_main("check", self.path, "--rev=-x")
        self.assertEqual(code, 1)
        self.assertIn("BLOCKED:", err)

    def test_rev_rejects_symlink_and_invalid_utf8(self):
        os.symlink("plan.md", "link.md")
        Path("bad.md").write_bytes(b"\xff\xfe\n")
        self.git("add", "link.md", "bad.md")
        self.git("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "y")
        rev = self.git("rev-parse", "HEAD").strip()
        self.assert_blocked("check", "link.md", "--rev", rev, needle=f"{rev}:link.md")
        self.assert_blocked("fingerprint", "bad.md", "--rev", rev, needle="UTF-8")

    def test_rev_rejects_valid_archive_receipt_using_revision_blobs(self):
        Path(self.path).write_text(fixture())
        gate.record(Path(self.path), "submit", "Author", "Model", "")
        gate.record(Path(self.path), "approve", "Reviewer", "Model", "reviewed")
        archived = (
            Path(self.path)
            .read_text()
            .replace("**Status:** ready", "**Status:** archived")
            .replace(
                "**Implementation verified by:** — | **Implementation verified:** —",
                f"**Implementation verified by:** Closer (Model) | **Implementation verified:** {NOW}",
            )
        )
        plans = Path("specification/plans")
        (plans / "archive").mkdir(parents=True)
        (plans / "archive/test.md").write_text(archived)
        (plans / "test.md").write_text(
            "<!-- plan-archive-receipt: 1 -->\n\n[Archived plan](archive/test.md)\n"
        )
        (plans / "README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n| [test](archive/test.md) | archived | Author (Model) | Reviewer (Model) | test |\n"
        )
        self.git("add", "specification")
        self.git(
            "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "archive"
        )
        rev = self.git("rev-parse", "HEAD").strip()
        (plans / "test.md").write_text("changed worktree\n")
        self.assert_blocked(
            "check", "specification/plans/test.md", "--rev", rev, needle="archive/test.md"
        )

    def test_rev_rejected_for_mutating_subcommands(self):
        before = Path(self.path).read_bytes()
        for cmd in ("submit", "approve", "request-changes", "invalidate", "migrate"):
            extra = (
                ["--summary", "s"]
                if cmd in ("approve", "request-changes")
                else ["--reason", "r"]
                if cmd == "invalidate"
                else []
            )
            with (
                self.subTest(cmd=cmd),
                contextlib.redirect_stderr(io.StringIO()),
                patch.object(
                    sys, "argv", ["review_gate.py", cmd, self.path, "--rev", self.rev, *extra]
                ),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    gate.main()
                self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(Path(self.path).read_bytes(), before)


class HandoffTests(unittest.TestCase):
    def setUp(self):
        import subprocess

        self.subprocess = subprocess
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        old = Path.cwd()
        os.chdir(directory.name)
        self.addCleanup(os.chdir, old)
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.plan = Path("specification/plans/test.md")
        self.index = self.plan.parent / "README.md"
        self.plan.parent.mkdir(parents=True)
        Path(".gitignore").write_text("/.agent-workflow/\n")
        self.plan.write_text(fixture())
        self.index.write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| [test.md](test.md) | draft | Author (Model) | — | fixture |\n"
        )
        self.commit("base", ".gitignore", str(self.plan), str(self.index))

    def git(self, *args):
        return self.subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, title, *paths):
        if paths:
            self.git("add", "--", *paths)
        self.git("commit", "--allow-empty", "-m", title)
        return self.git("rev-parse", "HEAD")

    def decision(self, action, findings="Evidence"):
        gate.record(self.plan, action, "Reviewer", "Model", findings if action != "submit" else "")
        return self.commit(action, str(self.plan), str(self.index))

    def check(self, role, start, landed, expected=None):
        blob = expected or self.git("rev-parse", f"{start}:{self.plan}")
        return gate.check_handoff(self.plan, role, "main", start, blob, landed)

    def test_rejection_and_approval_across_unrelated_commit(self):
        initial = self.git("rev-parse", "HEAD")
        submission = self.decision("submit")
        self.assertEqual(self.check("author", initial, submission)["outcome"], "author-submitted")
        rejection = self.decision("request-changes", "Preserve input | output")
        self.assertEqual(
            self.check("reviewer", submission, rejection)["outcome"], "review-changes-requested"
        )
        resubmission = self.decision("submit")
        approval = self.decision("approve")
        tip = self.commit("unrelated")
        receipt = self.check("reviewer", resubmission, approval)
        self.assertEqual(receipt["outcome"], "review-approved")
        self.assertEqual(receipt["tip"], tip)

    def test_handoff_returns_stored_pre_upgrade_digest(self):
        self.plan.write_text(fixture().replace("Read.", "Read [guide](old.md)."))
        guide = self.plan.parent / "old.md"
        guide.write_text("# Old\n")
        submitted = self.decision("submit")
        gate.record(self.plan, "approve", "Reviewer", "Model", "Evidence")
        approved = self.plan.read_text()
        old = gate.fingerprint_v2_link_targets(approved)
        self.plan.write_text(gate.substitute_metadata(approved, digest=old))
        landed = self.commit("approve", str(self.plan), str(self.index), str(guide))
        self.assertEqual(self.check("reviewer", submitted, landed)["fingerprint"], old)
        self.assertIn("VERIFIED", gate.check(gate.read_revision(landed, self.plan)))

    def test_unverified_receipt_and_dirty_or_changed_target_refused(self):
        start = self.decision("submit")
        with self.assertRaisesRegex(ValueError, "one plan-touching commit"):
            self.check("reviewer", start, start)
        landed = self.decision("approve")
        with self.assertRaisesRegex(ValueError, "different plan blob"):
            self.check("reviewer", start, landed, expected="0" * 40)
        original = self.index.read_text()
        self.index.write_text(original + "dirty\n")
        with self.assertRaisesRegex(ValueError, "Dirty plan or index"):
            self.check("reviewer", start, landed)
        self.index.write_text(original)
        self.git("branch", "plan/test")
        with self.assertRaisesRegex(ValueError, "Target resolution changed"):
            self.check("reviewer", start, landed)

    def test_contradictory_index_and_extra_plan_commit_refused(self):
        start = self.decision("submit")
        gate.record(self.plan, "approve", "Reviewer", "Model", "Evidence")
        clean = self.index.read_text()
        self.index.write_text(clean.replace("| ready |", "| draft |"))
        landed = self.commit("bad index", str(self.plan), str(self.index))
        with self.assertRaisesRegex(ValueError, "Plan index status"):
            self.check("reviewer", start, landed)
        self.index.write_text(clean)
        self.plan.write_text(self.plan.read_text() + "\nextra")
        self.commit("other plan commit", str(self.plan), str(self.index))
        with self.assertRaisesRegex(ValueError, "one plan-touching commit"):
            self.check("reviewer", start, landed)

    def test_author_blocker_and_changed_review_contract(self):
        start = self.git("rev-parse", "HEAD")
        self.plan.write_text(
            self.plan.read_text().replace("**Blocking:** None", "**Blocking:** Who owns this?")
        )
        blocked = self.commit("block", str(self.plan))
        self.assertEqual(self.check("author", start, blocked)["outcome"], "author-blocked")
        self.plan.write_text(
            self.plan.read_text().replace("**Blocking:** Who owns this?", "**Blocking:** None")
        )
        start = self.decision("submit")
        self.plan.write_text(self.plan.read_text().replace("Goal.", "Changed scope."))
        landed = self.decision("request-changes")
        with self.assertRaisesRegex(ValueError, "changed the normative fingerprint"):
            self.check("reviewer", start, landed)


if __name__ == "__main__":
    unittest.main()
