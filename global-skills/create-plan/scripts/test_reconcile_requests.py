"""Exercise request closure, old receipt links and v2 intake."""

from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest

import plan_records as backlog
from plan_operations import operation, replace
import reconcile_requests as reconcile
import request_records as records


class RequestArchiveTests(unittest.TestCase):
    def test_literal_delimiters_and_block_boundaries(self):
        text = (
            "``a ` [hidden](old) ``` b`` [one](old) `done`\n"
            "`multi\n[hidden](old)` [two](old)\n\n"
            "`unclosed\n\n[three](old) `later`\n\n"
            "````\n[hidden](old)\n```\n[hidden](old)\n`````\n[four](old)\n\n"
            "~~~\n[hidden](old)\n"
        )
        actual = reconcile.replace_links(text, lambda match: match[0].replace("(old)", "(new)"))
        expected = text
        for label in ("one", "two", "three", "four"):
            expected = expected.replace(f"[{label}](old)", f"[{label}](new)")
        self.assertEqual(actual, expected)

    def test_inline_boundaries_and_escape_parity(self):
        text = (
            r"\``[hidden](old)` [one](old)"
            + "\r\n\r\n"
            + "`unclosed\n\n[ two ](old)\n"
            + "`unclosed\n~~~\n[hidden](old)\n~~~\n[three](old)\n"
            + "`code\\` [four](old)\n"
        )
        expected = text
        for label in ("one", " two ", "three", "four"):
            expected = expected.replace(f"[{label}](old)", f"[{label}](new)")
        self.assertEqual(
            reconcile.replace_links(text, lambda match: match[0].replace("(old)", "(new)")),
            expected,
        )

    def test_examples_and_real_links_after_unmatched_brackets(self):
        text = (
            "unmatched [\n\n`[hidden](old)`\n\n"
            "    [hidden](old)\n\n> ~~~\n> [hidden](old)\n> ~~~\n\n"
            r"\[hidden](old)" + "\n\nunmatched [\n\n[real](old)\n\n"
            "ordinary paragraph\n    [continuation](old)\n"
        )
        expected = (
            text.replace("[real](old)", "[real](new)")
            .replace("[continuation](old)", "[continuation](new)")
            .replace("[after-fence](old)", "[after-fence](new)")
        )
        self.assertEqual(
            reconcile.replace_links(text, lambda match: match[0].replace("(old)", "(new)")),
            expected,
        )

    def test_labels_do_not_cross_blank_paragraphs(self):
        text = "unmatched [\r\n\r\nlabel](old)\n\n[multi\nline](old)"
        self.assertEqual(
            reconcile.replace_links(text, lambda match: match[0].replace("(old)", "(new)")),
            text.replace("[multi\nline](old)", "[multi\nline](new)"),
        )

    def test_block_boundaries_and_lazy_quote_continuation(self):
        text = (
            "unmatched `\n> [one](old) `done`\n"
            "> unmatched `\n>\n> [two](old) `done`\n"
            "> [multi\nline](old)\n"
            "[broken\n> label](old)\n"
            "[bad](old\n> destination)\n"
        )
        expected = text.replace("[one](old)", "[one](new)").replace("[two](old)", "[two](new)")
        expected = expected.replace("[multi\nline](old)", "[multi\nline](new)")
        self.assertEqual(
            reconcile.replace_links(text, lambda match: match[0].replace("(old)", "(new)")),
            expected,
        )

    def test_list_and_indented_code_contexts(self):
        text = (
            "# Heading\n    [hidden](old)\n\n"
            "paragraph\n>     [hidden](old)\n\n"
            "- item\n\n    [list](old)\n\n"
            "ordinary - prose\n    [continuation](old)\n[multi\nline](old)\n\n"
            "-     [hidden](old)\n\n"
            "-    [padded](old)\n  [continued](old)\n\n"
            "-\t  [hidden](old)\n\n"
            "- ~~~\n  - [hidden](old)\n  ~~~\n\n"
            "- ~~~\n- [sibling](old)\n\n"
            "- ~~~\n  [hidden](old)\n[after-fence](old)\n"
        )
        expected = text.replace("[list](old)", "[list](new)").replace(
            "[continuation](old)", "[continuation](new)"
        )
        expected = expected.replace("[multi\nline](old)", "[multi\nline](new)")
        expected = (
            expected.replace("[padded](old)", "[padded](new)")
            .replace("[continued](old)", "[continued](new)")
            .replace("[sibling](old)", "[sibling](new)")
        )
        expected = expected.replace("[after-fence](old)", "[after-fence](new)")
        self.assertEqual(
            reconcile.replace_links(text, lambda match: match[0].replace("(old)", "(new)")),
            expected,
        )

    def test_list_fence_structural_text_is_opaque(self):
        for opener, prefix in (("- ~~~", "  "), ("> - ~~~~", ">   ")):
            for token in ("> ", "- ", "# "):
                with self.subTest(opener=opener, token=token):
                    text = (
                        f"{opener}\n{prefix}{token}[hidden](old)\n{prefix}\n"
                        f'{prefix}~~~~~   \n\n[real](old#detail "Title")\n'
                    )
                    expected = text.replace("[real](old#detail", "[real](new#detail")
                    self.assertEqual(
                        reconcile.replace_links(
                            text, lambda match: match[0].replace("(old", "(new")
                        ),
                        expected,
                    )

    def test_quoted_list_fence_tab_columns(self):
        text = "> - ~~~\n> \t> [hidden](old)\n> \t~~~\n\n[real](old)\n"
        self.assertEqual(
            reconcile.replace_links(text, lambda match: match[0].replace("(old)", "(new)")),
            text.replace("[real](old)", "[real](new)"),
        )

    def test_quoted_fence_spacing_and_container_end(self):
        text = "> ~~~\n> [hidden](old)\n>~~~\n[one](old)\n\n> ~~~\n> [hidden](old)\n[two](old)\n"
        expected = text.replace("[one](old)", "[one](new)").replace("[two](old)", "[two](new)")
        self.assertEqual(
            reconcile.replace_links(text, lambda match: match[0].replace("(old)", "(new)")),
            expected,
        )

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.requests = self.root / backlog.REQUESTS
        self.plans = self.root / backlog.BACKLOG.parent
        self.request = self.requests / "2026-01-01-csv.md"
        self.write(self.root / ".gitignore", "/.agent-workflow/\n")
        self.write(self.requests / "README.md", "# Requests\n\n<!-- request-intake-format: 2 -->\n")
        self.write(
            self.plans / "archive/reader.md", "# Legacy\n**Status:** archived | **Updated:** old\n"
        )
        self.write(self.root / "tests.py", "# Delivery evidence\n")
        self.commit("base")

    def git(self, *argv):
        return subprocess.run(
            ["git", *argv], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-m", message)

    def inventory(
        self,
        path,
        *,
        v2=False,
        declined=False,
        fully_delivered=False,
        owners=None,
        legacy_fields=None,
        request_note="",
    ):
        header = "# CSV\n\n"
        if v2:
            header += "<!-- request-body-format: 2 -->\n\n"
        state = "declined" if declined else "planned"
        if legacy_fields:
            header += legacy_fields
        else:
            header += f"**Status:** {state}\n"
            if declined:
                header += "**Decline reason:** Out of current scope\n**Upstream plan:** —\n"
            else:
                header += "**Upstream plan:** [Reader](../plans/archive/reader.md)\n"
        if v2:
            header += "**Decision session:** `refs/heads/session/receipt`\n"
        original = header + "\n## Capability needed\n\n- **Q1:** UTF-8\n"
        items = [{"item": "Q1", "passage": "UTF-8", "state": "delivered", "evidence": ["tests.py"]}]
        if declined:
            items = []
            marker = "Q1"
        else:
            marker = "Q2"
            if not fully_delivered:
                original += "- **Q2:** UTF-16\n"
        if not fully_delivered:
            items.append(
                {
                    "item": marker,
                    "passage": "UTF-8" if declined else "UTF-16",
                    "state": "deferred",
                    "key": "other-encoding",
                    "source": f"workflow:request/{path.stem}#{marker}",
                    "reason": "Deferred",
                }
            )
        original += "\n" + request_note
        mapping = {
            "schema": 1,
            "owners": owners if owners is not None else ([] if declined else ["reader"]),
            "items": items,
        }
        body, inv = records.attestation_digests(original, mapping)
        mapping["attestation"] = {
            "complete": True,
            "reviewer": "Reviewer (Model)",
            "utc": "2026-11-25T10:00:00Z",
            "body_sha256": body,
            "inventory_sha256": inv,
        }
        return original + "## Request dispositions\n\n```json\n" + json.dumps(mapping) + "\n```\n"

    def apply(self, *, closing=None):
        with operation(self.root, "fixture reconciliation") as transaction:
            changes = reconcile.reconcile_changes(self.root, closing=closing)
            transaction.commit(changes)
        return changes

    def test_legacy_partial_delivery_dry_run_reconciliation_and_idempotence(self):
        body = self.inventory(self.request)
        self.write(self.request, body)
        link = self.root / "source.md"
        self.write(link, "[Old URL](specification/requests/2026-01-01-csv.md)\n")
        unrelated = self.requests / "2026-01-02-open.md"
        self.write(
            unrelated,
            "# Open\n\n**Status:** open\n**Upstream plan:** `specification/plans/reader.md`\n",
        )
        self.commit("requests")
        unrelated_original = unrelated.read_bytes()
        changes = reconcile.reconcile_changes(self.root)
        self.assertEqual(self.request.read_text(), body)
        self.assertFalse((self.root / backlog.BACKLOG).exists())
        self.assertEqual(self.apply(), changes)
        archive = self.requests / "archive" / self.request.name
        retained = records.parse_receipt(self.request, self.request.read_text())
        self.assertEqual(retained["body"], "archive/" + self.request.name)
        self.assertIn("UTF-16", archive.read_text())
        records.validate_inventory(archive.read_text(), archive, 1)
        self.assertEqual(link.read_text(), "[Old URL](specification/requests/2026-01-01-csv.md)\n")
        item = backlog.parse_backlog((self.root / backlog.BACKLOG).read_bytes())["other-encoding"]
        self.assertEqual(item.sources, ("workflow:request/2026-01-01-csv#Q2",))
        self.assertEqual(unrelated.read_bytes(), unrelated_original)
        self.assertEqual(self.apply(), [])

    def test_v2_archive_retargets_permanent_receipt_and_rejects_duplicate_intake(self):
        active_receipt = self.requests / "receipts" / self.request.name
        self.write(self.request, self.inventory(self.request, v2=True, fully_delivered=True))
        active_receipt.parent.mkdir()
        active_receipt.write_bytes(
            records.receipt(
                active_receipt, self.request, "planned", "refs/heads/session/receipt", "active"
            )
        )
        self.commit("v2 first decision")
        self.apply()
        self.assertFalse(self.request.exists())
        self.assertFalse((self.root / backlog.BACKLOG).exists())
        self.assertEqual(self.apply(), [])
        self.assertEqual(
            records.parse_receipt(active_receipt, active_receipt.read_text())["location"],
            "archived",
        )
        self.commit("archive")
        with tempfile.TemporaryDirectory() as worktree:
            self.git("worktree", "add", "-b", "session/duplicate", worktree, "main")
            root = Path(worktree).resolve()
            candidate = root / backlog.REQUESTS / self.request.name
            candidate.write_text("# Duplicate\n\n**Status:** open\n")
            with operation(root, "duplicate fixture") as transaction:
                with self.assertRaisesRegex(ValueError, "decision already exists"):
                    reconcile.decide(
                        root,
                        transaction,
                        candidate.relative_to(root),
                        "declined",
                        None,
                        "Duplicate",
                    )

    def test_v2_projection_protects_open_request_and_retargets_titled_fragment(self):
        source = Path(__file__).resolve().parents[3]
        shutil.copytree(source / "global-skills", self.root / "global-skills")
        shutil.copyfile(source / "package.json", self.root / "package.json")
        self.write(self.root / ".gitignore", "/.agent-workflow/\n/global-skills/\n/package.json\n")
        receipt = self.requests / "receipts" / self.request.name
        self.write(self.request, self.inventory(self.request, v2=True, fully_delivered=True))
        receipt.parent.mkdir()
        receipt.write_bytes(
            records.receipt(
                receipt, self.request, "planned", "refs/heads/session/receipt", "active"
            )
        )
        other = self.requests / "2026-01-02-open.md"
        self.write(
            other,
            f'# Open\n\n**Status:** open\n\n``[```]`` [source\nlabel]({self.request.name}#detail "Snapshot") `done`\n',
        )
        document = self.root / "source.md"
        literal = f"`[` and `[code](specification/requests/{self.request.name})`\n\n```\n[\n```\n"
        link = f"specification/requests/{self.request.name}"
        self.write(
            document,
            literal
            + f'``[```]`` [source\nlabel]({link}#detail "Title") `done` and `[ ` [second]({link})\n',
        )
        visible = f'\\` [escaped]({link}#detail "Title")\n```code``` [triple]({link}#detail "Title")\n[label `]`]({link}#detail "Title")\n'
        self.write(document, document.read_text() + visible)
        self.commit("v2 citations")
        for prefix in (r"\` ", "```code``` ", ""):
            label = "source `]`" if not prefix else "source"
            self.write(
                other,
                f'# Open\n\n**Status:** open\n\n{prefix}[{label}]({self.request.name}#detail "Snapshot")\n',
            )
            before = {p: p.read_bytes() for p in (self.request, receipt, other, document)}
            for args in ([], ["--apply"]):
                result = subprocess.run(
                    ["bun", "run", "plans:records", "reconcile", *args],
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(other.name, result.stderr)
                self.assertIn(self.request.name, result.stderr)
                self.assertEqual({p: p.read_bytes() for p in before}, before)
                self.assertFalse((self.requests / "archive" / self.request.name).exists())
        self.write(
            other,
            f'# Open\n\n**Status:** open\n\n``[```]`` [source\nlabel]({self.request.name}#detail "Snapshot") `done`\n',
        )
        originals = {p: p.read_bytes() for p in (self.request, receipt, other, document)}
        with self.assertRaisesRegex(ValueError, "protected citation.*2026-01-01-csv.md"):
            reconcile.reconcile_changes(self.root)
        with self.assertRaisesRegex(ValueError, "protected citation"):
            self.apply()
        for args in ([], ["--apply"]):
            result = subprocess.run(
                ["bun", "run", "plans:records", "reconcile", *args],
                cwd=self.root,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("protected citation", result.stderr)
            self.assertIn(other.name, result.stderr)
            self.assertIn(self.request.name, result.stderr)
        self.assertEqual({p: p.read_bytes() for p in originals}, originals)
        self.assertFalse((self.requests / "archive" / self.request.name).exists())
        self.write(
            other,
            f'# Open\n\n**Status:** open\n\n- ~~~\n  > [example]({self.request.name})\n  ~~~\n\n[real]({self.request.name}#detail "Title")\n',
        )
        before = {p: p.read_bytes() for p in (self.request, receipt, other, document)}
        for args in ([], ["--apply"]):
            result = subprocess.run(
                ["bun", "run", "plans:records", "reconcile", *args],
                cwd=self.root,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(other.name, result.stderr)
            self.assertIn(self.request.name, result.stderr)
            self.assertEqual({p: p.read_bytes() for p in before}, before)
            self.assertFalse((self.requests / "archive" / self.request.name).exists())
        for prefix in (
            "unmatched `\n> ",
            "> unmatched `\n>\n> ",
            "unfinished `\n---\n",
            "unfinished `\n***\n",
            "unfinished `\n* * *\n",
            "unfinished `\n- - -\n",
            "- ~~~\n- ",
        ):
            self.write(
                other,
                f'# Open\n\n**Status:** open\n\n{prefix}[source]({self.request.name}#detail "Snapshot") `done`\n',
            )
            before = {p: p.read_bytes() for p in (self.request, receipt, other, document)}
            for args in ([], ["--apply"]):
                result = subprocess.run(
                    ["bun", "run", "plans:records", "reconcile", *args],
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(other.name, result.stderr)
                self.assertIn(self.request.name, result.stderr)
                self.assertEqual({p: p.read_bytes() for p in before}, before)
                self.assertFalse((self.requests / "archive" / self.request.name).exists())
        self.write(
            other,
            f'# Open\n\n**Status:** open\n\n- item\n\n    [list]({self.request.name}#detail "Snapshot")\n',
        )
        before = other.read_bytes()
        for args in ([], ["--apply"]):
            result = subprocess.run(
                ["bun", "run", "plans:records", "reconcile", *args],
                cwd=self.root,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(other.name, result.stderr)
            self.assertIn(self.request.name, result.stderr)
            self.assertEqual(other.read_bytes(), before)
        for prefix in ("unmatched [\n\n", "ordinary paragraph\n    "):
            self.write(
                other, f"# Open\n\n**Status:** open\n\n{prefix}[source]({self.request.name})\n"
            )
            before = other.read_bytes()
            for args in ([], ["--apply"]):
                result = subprocess.run(
                    ["bun", "run", "plans:records", "reconcile", *args],
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(other.name, result.stderr)
                self.assertIn(self.request.name, result.stderr)
                self.assertEqual(other.read_bytes(), before)
        examples = f"unmatched [\n\n`[hidden]({self.request.name})`\n\n    [hidden]({self.request.name})\n\n> ~~~\n> [hidden]({self.request.name})\n> ~~~\n\n\\[hidden]({self.request.name})\n"
        examples += f"- ~~~\n  > [hidden]({self.request.name})\n  ~~~\n\n"
        examples += f"-     [hidden]({self.request.name})\n\n- ~~~\n  - [hidden]({self.request.name})\n  ~~~\n\n"
        examples += f"Heading\n===\n    [hidden]({self.request.name})\n\nordinary\n***\n    [hidden]({self.request.name})\n\n"
        examples += f"# Heading\n    [hidden]({self.request.name})\n\nparagraph\n>     [hidden]({self.request.name})\n"
        self.write(
            other,
            f"# Open\n\n**Status:** open\n\n[source](receipts/{self.request.name})\n\n" + examples,
        )
        document_examples = examples.replace(self.request.name, link)
        controls = (
            f"unmatched [\n\n[real]({link})\n\nordinary paragraph\n    [continuation]({link})\n"
        )
        controls += f'\n- ~~~\n  > [hidden]({link})\n  ~~~\n\n[after]({link}#detail "Title")\n'
        controls += f'\n- item\n\n    [list]({link}#detail "Title")\n'
        quote_controls = f'unmatched `\n> [quote]({link}#detail "Title") `done`\n> unmatched `\n>\n> [next]({link}#detail "Title") `done`\n'
        boundary_controls = f'- ~~~\n- [sibling]({link}#detail "Title") `done`\n\n'
        boundary_controls += f'unfinished `\n---\n[setext]({link}#detail "Title") `done`\n\nunfinished `\n***\n[thematic]({link}#detail "Title") `done`\n'
        self.write(
            document,
            document.read_text()
            + "\n"
            + boundary_controls
            + "\n"
            + document_examples
            + "\n"
            + controls
            + "\n"
            + quote_controls,
        )
        for args in ([], ["--apply"]):
            result = subprocess.run(
                ["bun", "run", "plans:records", "reconcile", *args],
                cwd=self.root,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            f'specification/requests/archive/{self.request.name}#detail "Title"',
            document.read_text(),
        )
        self.assertIn(
            f"[second](specification/requests/receipts/{self.request.name})", document.read_text()
        )
        self.assertEqual(
            document.read_text().count(
                f'specification/requests/archive/{self.request.name}#detail "Title"'
            ),
            11,
        )
        self.assertIn("\\` [escaped]", document.read_text())
        self.assertIn("```code``` [triple]", document.read_text())
        self.assertIn("[label `]`]", document.read_text())
        self.assertIn(examples, other.read_text())
        self.assertIn(document_examples, document.read_text())
        self.assertIn(
            f"[real](specification/requests/receipts/{self.request.name})", document.read_text()
        )
        self.assertIn(
            f"[continuation](specification/requests/receipts/{self.request.name})",
            document.read_text(),
        )
        self.assertIn(
            f'[list](specification/requests/archive/{self.request.name}#detail "Title")',
            document.read_text(),
        )
        self.assertIn(f"- ~~~\n  > [hidden]({link})\n  ~~~", document.read_text())
        self.assertIn(
            f'[after](specification/requests/archive/{self.request.name}#detail "Title")',
            document.read_text(),
        )
        self.assertIn(
            boundary_controls.replace(link, f"specification/requests/archive/{self.request.name}"),
            document.read_text(),
        )
        self.assertIn(
            quote_controls.replace(link, f"specification/requests/archive/{self.request.name}"),
            document.read_text(),
        )
        self.assertTrue(document.read_text().startswith(literal))
        self.assertIn("``[```]`` [source\nlabel]", document.read_text())
        self.assertIn("`done`", document.read_text())
        self.assertEqual(self.apply(), [])

    def test_historical_plan_citation_reports_destination_and_owning_workflow(self):
        source = Path(__file__).resolve().parents[3]
        shutil.copytree(source / "global-skills", self.root / "global-skills")
        shutil.copyfile(source / "package.json", self.root / "package.json")
        self.write(self.root / ".gitignore", "/.agent-workflow/\n/global-skills/\n/package.json\n")
        receipt = self.requests / "receipts" / self.request.name
        self.write(self.request, self.inventory(self.request, v2=True, fully_delivered=True))
        receipt.parent.mkdir()
        receipt.write_bytes(
            records.receipt(
                receipt, self.request, "planned", "refs/heads/session/receipt", "active"
            )
        )
        history = self.plans / "archive/history.md"
        link = f"../../requests/{self.request.name}"
        self.write(history, f"# Historical\n\n[source]({link})\n")
        self.commit("historical citation")
        before = {p: p.read_bytes() for p in (history, self.request, receipt)}
        for args in ([], ["--apply"]):
            result = subprocess.run(
                ["bun", "run", "plans:records", "reconcile", *args],
                cwd=self.root,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            for expected in (
                "specification/plans/archive/history.md",
                link,
                "owning record's workflow",
            ):
                self.assertIn(expected, result.stderr)
            self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertFalse((self.requests / "archive" / self.request.name).exists())

    def test_neutral_stamped_request_citation_stays_protected(self):
        from test_review_gate import fixture

        review = reconcile.review_gate
        plan = self.plans / "reader-followup.md"
        self.write(
            plan, fixture().replace("Read.", f"Read [source](../requests/{self.request.name}).")
        )
        index = self.plans / "README.md"
        index.write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"
            "| [reader-followup.md](reader-followup.md) | draft | Author (Model) | — | fixture |\n"
        )
        self.write(self.request, self.inventory(self.request, v2=True, fully_delivered=True))
        review.record(plan, "submit", "Author", "Model", "")
        review.record(plan, "approve", "Reviewer", "Model", "reviewed")
        receipt = self.requests / "receipts" / self.request.name
        receipt.parent.mkdir()
        receipt.write_bytes(
            records.receipt(
                receipt, self.request, "planned", "refs/heads/session/receipt", "active"
            )
        )
        self.commit("approved normative citation")
        before = {p: p.read_bytes() for p in (plan, index, self.request, receipt)}
        for run in (lambda: reconcile.reconcile_changes(self.root), self.apply):
            with self.assertRaisesRegex(ValueError, "invalidate stamped links.*protected citation"):
                run()
            self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_multiple_owners_and_collisions_leave_work_intact(self):
        active = self.plans / "follow-up.md"
        self.write(
            active,
            "# Follow-up\n\n**Status:** draft | **Updated:** 2026-11-25T10:00:00Z\n"
            "**Authors:** Agent (Model) | **Created:** 2026-11-25T10:00:00Z\n"
            "**Verified by:** — | **Verified:** — | **Verification:** pending\n"
            "**Verified hash:** —\n**Implementation verified by:** — | **Implementation verified:** —\n\n## Goal\nFollow up.\n",
        )
        self.write(self.request, self.inventory(self.request, owners=["reader", "follow-up"]))
        self.commit("multiple owners")
        self.assertEqual(self.apply(closing="reader"), [])
        archive = self.requests / "archive" / self.request.name
        self.write(archive, "collision")
        before = self.request.read_bytes()
        with self.assertRaisesRegex(ValueError, "destination already exists"):
            self.apply(closing="follow-up")
        self.assertEqual(self.request.read_bytes(), before)
        self.assertEqual(archive.read_text(), "collision")

    def test_decision_blocks_reimport_of_removed_open_legacy_request(self):
        self.write(
            self.root / ".gitignore", "/.agent-workflow/\n/specification/requests/.pending/\n"
        )
        tracked_open = self.requests / "2026-01-02-tracked.md"
        original = "# Request\n\n**Status:** open\n**Upstream plan:** —\n\n## Capability needed\n\nCSV support.\n"
        self.write(self.request, original)
        self.write(tracked_open, original)
        self.commit("tracked open legacy requests")
        self.request.unlink()
        self.commit("remove old open request before adoption")
        pending = self.requests / ".pending" / self.request.name
        fresh = original.replace("# Request\n", "# Request\n<!-- request-body-format: 2 -->\n")
        self.write(pending, fresh)

        with tempfile.TemporaryDirectory() as worktree:
            self.git("worktree", "add", "-b", "session/open-legacy", worktree, "main")
            root = Path(worktree).resolve()
            candidate = self.request.relative_to(self.root)
            self.write(root / candidate, pending.read_text())
            with operation(root, "fixture decision") as transaction:
                with self.assertRaisesRegex(ValueError, "prior history on main"):
                    reconcile.decide(
                        root, transaction, candidate, "declined", None, "Outside scope"
                    )
            self.assertEqual((root / candidate).read_text(), fresh)
            self.assertEqual(pending.read_text(), fresh)
            self.assertFalse((root / candidate.parent / "receipts" / candidate.name).exists())

            existing = tracked_open.relative_to(self.root)
            with operation(root, "fixture decision") as transaction:
                self.assertIn(
                    "DECIDED",
                    reconcile.decide(
                        root, transaction, existing, "declined", None, "Outside scope"
                    ),
                )
            self.assertEqual(records.request_status((root / existing).read_text()), "declined")
            self.assertEqual(tracked_open.read_text(), original)

    def test_compound_legacy_owner_fields_keep_prose_and_both_owner_links(self):
        self.write(
            self.plans / "archive/follow-up.md",
            "# Legacy\n**Status:** archived | **Updated:** old\n",
        )
        fields = (
            "**Status:** planned — [Reader](../plans/archive/reader.md) covers Q1 | **Requested:** 2026-01-01\n"
            "**Upstream plan:** [Reader](../plans/archive/reader.md); held-out review: "
            "[Follow-up](../plans/archive/follow-up.md) covers Q2.\n"
            "**Verification:** Expanded into [Reader](../plans/archive/reader.md); review tracked there.\n"
        )
        self.write(
            self.request,
            self.inventory(self.request, owners=["reader", "follow-up"], legacy_fields=fields),
        )
        self.commit("legacy compound decision")
        self.apply()
        archive = self.requests / "archive" / self.request.name
        body = archive.read_text()
        self.assertIn("planned — [Reader](../../plans/archive/reader.md) covers Q1", body)
        self.assertIn(
            "held-out review: [Follow-up](../../plans/archive/follow-up.md) covers Q2.", body
        )
        self.assertIn(
            "Expanded into [Reader](../../plans/archive/reader.md); review tracked there.", body
        )
        records.validate_inventory(body, archive, 1)

    def test_mixed_owner_references_keep_request_active_and_require_complete_inventory(self):
        active = self.plans / "follow-up.md"
        self.write(
            active,
            "# Follow-up\n\n**Status:** draft | **Updated:** 2026-11-25T10:00:00Z\n"
            "**Authors:** Agent (Model) | **Created:** 2026-11-25T10:00:00Z\n"
            "**Verified by:** — | **Verified:** — | **Verification:** pending\n"
            "**Verified hash:** —\n**Implementation verified by:** — | **Implementation verified:** —\n\n",
        )
        fields = (
            "**Status:** planned\n**Upstream plan:** [Reader](../plans/archive/reader.md) "
            "and `specification/plans/follow-up.md`\n"
        )
        for owners in (["reader", "follow-up"], ["reader"]):
            with self.subTest(owners=owners):
                body = self.inventory(
                    self.request, owners=owners, legacy_fields=fields, fully_delivered=True
                )
                self.write(self.request, body)
                self.commit("mixed owner references")
                if len(owners) == 1:
                    with self.assertRaisesRegex(ValueError, "missing from the disposition owners"):
                        self.apply()
                else:
                    self.assertEqual(self.apply(), [])
                self.assertEqual(self.request.read_text(), body)
                self.assertFalse((self.requests / "archive" / self.request.name).exists())

    def test_closing_one_owner_retargets_surviving_body_without_changing_attestation(self):
        active = self.plans / "follow-up.md"
        self.write(
            active,
            "# Follow-up\n\n**Status:** draft | **Updated:** 2026-11-25T10:00:00Z\n"
            "**Authors:** Agent (Model) | **Created:** 2026-11-25T10:00:00Z\n"
            "**Verified by:** — | **Verified:** — | **Verification:** pending\n"
            "**Verified hash:** —\n**Implementation verified by:** — | **Implementation verified:** —\n\n",
        )
        reader = self.plans / "reader.md"
        self.write(reader, active.read_text())
        (self.plans / "archive/reader.md").unlink()
        fields = "**Status:** planned\n**Upstream plan:** [Reader](../plans/reader.md) and [Follow-up](../plans/follow-up.md)\n"
        body = self.inventory(
            self.request, owners=["reader", "follow-up"], legacy_fields=fields, fully_delivered=True
        )
        self.write(self.request, body)
        self.commit("live owners")
        original_digest = records.read_inventory(body)[1]["attestation"]["body_sha256"]
        stale = body.replace("UTF-8", "UTF-8 edited", 1)
        self.write(self.request, stale)
        with self.assertRaisesRegex(ValueError, "2026-01-01-csv.md.*attestation"):
            self.apply(closing="reader")
        self.assertEqual(self.request.read_text(), stale)
        self.write(self.request, body)
        self.apply(closing="reader")
        updated = self.request.read_text()
        self.assertIn("../plans/archive/reader.md", updated)
        self.assertIn("../plans/follow-up.md", updated)
        self.assertEqual(
            records.attestation_digests(*records.read_inventory(updated))[0], original_digest
        )

    def test_unconsumed_owner_paths_refuse_attestation_and_reconciliation(self):
        source = Path(__file__).resolve().parents[3]
        shutil.copytree(source / "global-skills", self.root / "global-skills")
        shutil.copyfile(source / "package.json", self.root / "package.json")
        self.write(self.root / ".gitignore", "/.agent-workflow/\n/global-skills/\n/package.json\n")
        active = self.plans / "follow-up.md"
        self.write(
            active,
            "# Follow-up\n\n**Status:** draft | **Updated:** 2026-11-25T10:00:00Z\n"
            "**Authors:** Agent (Model) | **Created:** 2026-11-25T10:00:00Z\n"
            "**Verified by:** — | **Verified:** — | **Verification:** pending\n"
            "**Verified hash:** —\n**Implementation verified by:** — | **Implementation verified:** —\n\n",
        )
        fields = "**Status:** planned\n**Upstream plan:** [Reader](../plans/archive/reader.md) and `specification/plans/follow-up.md`\n"
        canonical = self.inventory(
            self.request, owners=["reader"], legacy_fields=fields, fully_delivered=True
        )
        malformed = canonical.replace(
            "specification/plans/follow-up.md", "specification/plans/./follow-up.md"
        )
        self.write(self.request, malformed)
        self.commit("incomplete old attestation")
        for args in (
            [
                "request-attest",
                str(self.request.relative_to(self.root)),
                "--agent",
                "Reviewer",
                "--model",
                "Model",
            ],
            ["reconcile"],
            ["reconcile", "--apply"],
        ):
            result = subprocess.run(
                ["bun", "run", "plans:records", *args],
                cwd=self.root,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            for expected in (
                self.request.name,
                "Upstream plan",
                "specification/plans/./follow-up.md",
            ):
                self.assertIn(expected, result.stderr)
            self.assertEqual(self.request.read_text(), malformed)
        self.assertFalse((self.requests / "archive" / self.request.name).exists())
        self.assertFalse((self.root / backlog.BACKLOG).exists())
        self.write(self.request, canonical)
        with self.assertRaisesRegex(ValueError, "missing from the disposition owners"):
            self.apply()
        corrected = self.inventory(
            self.request, owners=["reader", "follow-up"], legacy_fields=fields, fully_delivered=True
        )
        self.write(self.request, corrected)
        self.assertEqual(self.apply(), [])
        relative = corrected.replace(
            "**Status:** planned", "**Status:** planned — [bad](../plans/./follow-up.md)"
        )
        self.write(self.request, relative)
        with self.assertRaisesRegex(ValueError, "Status field.*../plans/./follow-up.md"):
            self.apply()

    def test_related_requests_can_move_together_with_their_original_links(self):
        related = self.requests / "2026-01-02-related.md"
        self.write(related, self.inventory(related, fully_delivered=True))
        note = f"See also [related]({related.name}).\n\n"
        self.write(
            self.request, self.inventory(self.request, fully_delivered=True, request_note=note)
        )
        self.commit("related archived owners")
        self.apply()
        archived = self.requests / "archive" / self.request.name
        self.assertIn(note.strip(), archived.read_text())
        self.assertTrue((archived.parent / related.name).is_file())
        records.validate_inventory(archived.read_text(), archived, 1)

    def test_final_decline_survives_as_backlog_item(self):
        self.write(self.request, self.inventory(self.request, declined=True))
        self.commit("decline")
        self.apply()
        self.assertIn("other-encoding", (self.root / backlog.BACKLOG).read_text())
        self.assertEqual(
            records.parse_receipt(self.request, self.request.read_text())["reason"],
            "Out of current scope",
        )

    POINTER = (
        "This backlog is frozen. Deferred work is tracked in [issues labelled deferred]"
        "(https://github.com/<owner>/<repo>/issues?q=label%3Adeferred).\n"
    )

    def frozen_backlog(self, items):
        marker = "<!-- backlog-format: 1 -->\n"
        text = backlog.render_backlog(items).decode().replace(marker, marker + "\n" + self.POINTER)
        self.write(self.root / backlog.BACKLOG, text)
        self.commit("frozen backlog")
        return (self.root / backlog.BACKLOG).read_bytes()

    def test_frozen_backlog_refuses_new_or_changed_deferrals_only(self):
        self.write(self.request, self.inventory(self.request))
        original_request = self.request.read_bytes()
        # A new key would add a row.
        frozen = self.frozen_backlog({})
        self.assertIn("label%3Adeferred", frozen.decode())
        with self.assertRaisesRegex(
            ValueError, "Backlog is frozen; record deferred work as an issue"
        ):
            self.apply()
        self.assertEqual((self.root / backlog.BACKLOG).read_bytes(), frozen)
        self.assertEqual(self.request.read_bytes(), original_request)
        # The same key with a changed source set would rewrite the row.
        existing = backlog.Item("other-encoding", "UTF-16 (Deferred)", ("tests.py",), None)
        frozen = self.frozen_backlog({"other-encoding": existing})
        with self.assertRaisesRegex(ValueError, "Backlog is frozen"):
            self.apply()
        self.assertEqual((self.root / backlog.BACKLOG).read_bytes(), frozen)
        self.assertEqual(self.request.read_bytes(), original_request)

    def test_frozen_backlog_lets_a_closure_with_present_deferrals_pass(self):
        self.write(self.request, self.inventory(self.request))
        present = backlog.Item(
            "other-encoding",
            "UTF-16 (Deferred)",
            ("workflow:request/2026-01-01-csv#Q2",),
            None,
        )
        frozen = self.frozen_backlog({"other-encoding": present})
        changes = self.apply()
        self.assertTrue(changes)
        self.assertEqual((self.root / backlog.BACKLOG).read_bytes(), frozen)
        self.assertTrue((self.requests / "archive" / self.request.name).is_file())

    def test_withdrawal_attestation_and_reconciliation(self):
        self.write(self.root / "package.json", '{"name":"fixture"}')
        commit = self.git("rev-parse", "HEAD").strip()
        citation = f"fixture@{commit}:tests.py#decision"
        for v2 in (False, True):
            body, inventory = records.read_inventory(self.inventory(self.request, v2=v2))
            body += "- **Q3:** Withdrawal requested.\n\n"
            inventory["items"].append(
                {
                    "item": "Q3",
                    "passage": "Withdrawal requested.",
                    "state": "withdrawn",
                    "reason": "Requester withdrew it",
                    "evidence": [citation],
                }
            )
            inventory.pop("attestation")
            self.write(
                self.request,
                body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n",
            )
            if v2:
                receipt = self.requests / "receipts" / self.request.name
                receipt.parent.mkdir(exist_ok=True)
                receipt.write_bytes(
                    records.receipt(
                        receipt, self.request, "planned", "refs/heads/session/receipt", "active"
                    )
                )
            with operation(self.root, "attest") as transaction:
                reconcile.attest(
                    self.root, transaction, self.request.relative_to(self.root), "Reviewer", "Model"
                )
            self.commit("attested withdrawal")
            preview = reconcile.reconcile_changes(self.root)
            self.assertEqual(preview, self.apply())
            archive = self.requests / "archive" / self.request.name
            self.assertIn(citation, archive.read_text())
            self.assertIn("Withdrawal requested.", archive.read_text())
            retained = records.parse_receipt(
                receipt if v2 else self.request, (receipt if v2 else self.request).read_text()
            )
            self.assertEqual(retained["decision"], "planned")
            self.assertEqual(
                retained["decision_session"], "refs/heads/session/receipt" if v2 else None
            )
            self.assertEqual(
                list(backlog.parse_backlog((self.root / backlog.BACKLOG).read_bytes())),
                ["other-encoding"],
            )
            self.assertEqual(self.apply(), [])
            if not v2:
                self.request.unlink()
                archive.unlink()
                (self.root / backlog.BACKLOG).unlink()
                self.commit("reset fixture")

    def test_withdrawal_rejects_bad_rows_and_sources(self):
        self.write(self.root / "package.json", '{"name":"fixture"}')
        commit = self.git("rev-parse", "HEAD").strip()
        valid = f"fixture@{commit}:tests.py"
        body, inventory = records.read_inventory(self.inventory(self.request, fully_delivered=True))
        item = {
            "item": "Q1",
            "passage": "UTF-8",
            "state": "withdrawn",
            "reason": "Withdrawn",
            "evidence": [valid],
        }
        for update in (
            {"reason": " "},
            {"evidence": []},
            {"key": "extra"},
            {"evidence": ["tests.py"]},
            {"evidence": [f"fixture@{commit[:7]}:tests.py"]},
            {"evidence": [f"fixture@{commit}:./tests.py"]},
            {"evidence": [f"foreign@{commit}:tests.py"]},
            {"evidence": [f"fixture@{commit}:missing"]},
            {"evidence": [f"fixture@{commit}:specification"]},
        ):
            with self.subTest(update=update):
                inventory["items"] = [dict(item, **update)]
                inventory.pop("attestation", None)
                self.write(
                    self.request,
                    body
                    + "## Request dispositions\n\n```json\n"
                    + json.dumps(inventory)
                    + "\n```\n",
                )
                with operation(self.root, "attest") as transaction:
                    with self.assertRaises(ValueError):
                        reconcile.attest(
                            self.root,
                            transaction,
                            self.request.relative_to(self.root),
                            "Reviewer",
                            "Model",
                        )
        inventory["items"] = [item]
        self.write(
            self.request,
            body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n",
        )
        with operation(self.root, "attest") as transaction:
            reconcile.attest(
                self.root, transaction, self.request.relative_to(self.root), "Reviewer", "Model"
            )
        self.commit("attested")
        for old, new in (("Withdrawn", "Changed"), (valid, valid + "#changed")):
            original = self.request.read_text()
            self.write(self.request, original.replace(old, new))
            with self.assertRaisesRegex(ValueError, "attestation"):
                self.apply()
            self.write(self.request, original)

    def test_withdrawal_rejects_unreachable_and_nonregular_sources(self):
        self.write(self.root / "package.json", '{"name":"fixture"}')
        (self.root / "link").symlink_to("tests.py")
        (self.root / "binary").write_bytes(b"\xff")
        self.commit("nonregular and binary evidence")
        commit = self.git("rev-parse", "HEAD").strip()
        self.git("switch", "-c", "other")
        self.write(self.root / "other.txt", "withdrawn\n")
        self.commit("unreachable decision")
        unreachable = self.git("rev-parse", "HEAD").strip()
        self.git("switch", "main")
        body, inventory = records.read_inventory(self.inventory(self.request, fully_delivered=True))
        for ref in (
            f"fixture@{commit}:link",
            f"fixture@{commit}:binary",
            f"fixture@{unreachable}:other.txt",
        ):
            inventory["items"] = [
                {
                    "item": "Q1",
                    "passage": "UTF-8",
                    "state": "withdrawn",
                    "reason": "Withdrawn",
                    "evidence": [ref],
                }
            ]
            inventory.pop("attestation", None)
            self.write(
                self.request,
                body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n",
            )
            with operation(self.root, "attest") as transaction:
                with self.assertRaises(ValueError):
                    reconcile.attest(
                        self.root,
                        transaction,
                        self.request.relative_to(self.root),
                        "Reviewer",
                        "Model",
                    )
        declined, inventory = records.read_inventory(self.inventory(self.request, declined=True))
        inventory["items"] = [
            {
                "item": "Q1",
                "passage": "UTF-8",
                "state": "withdrawn",
                "reason": "Withdrawn",
                "evidence": [f"fixture@{commit}:tests.py"],
            }
        ]
        inventory.pop("attestation", None)
        self.write(
            self.request,
            declined + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n",
        )
        with operation(self.root, "attest") as transaction:
            with self.assertRaisesRegex(ValueError, "planned request"):
                reconcile.attest(
                    self.root, transaction, self.request.relative_to(self.root), "Reviewer", "Model"
                )
