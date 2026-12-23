"""Verify backlog changes and versioned request records."""

import contextlib
import io
import os
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

import plan_history
import plan_records as records
import request_records as requests
import review_gate
from test_review_gate import fixture


class HistorySplitTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        old = os.getcwd()
        os.chdir(directory.name)
        self.addCleanup(os.chdir, old)
        self.root = Path.cwd().resolve()
        self.plan = Path("specification/plans/test.md")
        self.plan.parent.mkdir(parents=True)
        self.plan.write_text(fixture())
        self.plan.with_name("README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"
            "| [test.md](test.md) | draft | Author (Model) | — | fixture |\n"
        )
        review_gate.record(self.plan, "submit", "Author", "Model", "")
        review_gate.record(self.plan, "approve", "Reviewer", "Model", "reviewed")

    def split(self):
        return records.history_split(self.root, self.plan, "bun run plans:records history-split")

    def test_split_moves_sections_without_changing_fingerprint_or_check(self):
        before = self.plan.read_text()
        result_before = review_gate.check(before, require_ready=True)
        self.assertIn("OK: specification/plans/test.md history moved to", self.split())
        after = self.plan.read_text()
        sidecar = self.plan.parent / "history/test.md"
        history = sidecar.read_text()
        self.assertNotIn("## Plan review history", after)
        self.assertIn(plan_history.pointer("test") + "\n\n", after)
        for name in plan_history.HISTORY_SECTIONS:
            start = before.index(f"## {name}")
            end = before.find("\n## ", start + 1)
            self.assertIn(before[start : end if end != -1 else len(before)].rstrip("\n"), history)
        self.assertEqual(review_gate.fingerprint(before), review_gate.fingerprint(after))
        self.assertEqual(
            result_before, review_gate.check(review_gate.read(self.plan), require_ready=True)
        )
        self.assertEqual(
            review_gate.metadata(after)["digest"], review_gate.metadata(before)["digest"]
        )

    def run_main(self):
        err = io.StringIO()
        argv = ["plan_records.py", "history-split", str(self.plan)]
        with (
            patch.object(sys, "argv", argv),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
        ):
            return records.main(), err.getvalue()

    def test_split_that_changes_check_or_fingerprint_is_blocked(self):
        before = self.plan.read_bytes()
        sidecar = self.plan.parent / "history/test.md"
        real_check = review_gate.check
        calls = {"count": 0}

        def check(text, **kwargs):
            calls["count"] += 1
            result = real_check(text, **kwargs)
            return result if calls["count"] == 1 else result + " (changed)"

        with patch.object(review_gate, "check", side_effect=check):
            code, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("BLOCKED:", err)
        self.assertIn("check result", err)
        self.assertEqual(self.plan.read_bytes(), before)
        self.assertFalse(sidecar.exists())

        values = iter(range(100))
        with patch.object(review_gate, "stamp_algorithm", return_value=lambda text: next(values)):
            code, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("BLOCKED:", err)
        self.assertIn("fingerprint", err)
        self.assertEqual(self.plan.read_bytes(), before)
        self.assertFalse(sidecar.exists())

    def test_refusals_leave_both_files_unchanged(self):
        sidecar = self.plan.parent / "history/test.md"
        good = self.plan.read_text()
        cases = {
            "archived": (Path("specification/plans/archive/test.md"), None, "archived"),
            "history file": (Path("specification/plans/history/test.md"), None, "history file"),
        }
        for label, (path, _, needle) in cases.items():
            with self.subTest(label):
                with self.assertRaisesRegex(ValueError, needle):
                    records.history_split(self.root, path, "cmd")
        self.plan.write_text(good.replace("**Status:** ready", "**Status:** stub", 1))
        with self.assertRaisesRegex(ValueError, "stub plan cannot be split"):
            self.split()
        self.plan.write_text(good.replace("## Change log", "## Changes"))
        with self.assertRaisesRegex(ValueError, "exactly one ## Change log"):
            self.split()
        self.plan.write_text(good)
        sidecar.parent.mkdir()
        sidecar.write_text("existing\n")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.split()
        sidecar.unlink()
        self.assertEqual(self.plan.read_text(), good)
        self.split()
        with self.assertRaisesRegex(ValueError, "already has a history pointer"):
            self.split()


class RecordTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        (self.root / records.BACKLOG.parent).mkdir(parents=True)
        for name in ("first.md", "second.md"):
            (self.root / name).write_text("# Source\n")

    def test_backlog_merge_and_promotion_preserve_sources(self):
        add = lambda key, summary, source: records.put_backlog(
            self.root, key, summary, [source], "fixture add"
        )
        self.assertIn(
            "BACKLOG:", add("csv-encoding", "Future input | encoding\nchoices", "first.md")
        )
        self.assertIn("NOOP:", add("csv-encoding", "Future input | encoding choices", "first.md"))
        self.assertIn(
            "BACKLOG:", add("csv-encoding", "Future input | encoding choices", "second.md")
        )
        path = self.root / records.BACKLOG
        before = path.read_bytes()
        self.assertEqual(records.render_backlog(records.parse_backlog(before)), before)
        with self.assertRaisesRegex(ValueError, "belongs to backlog key"):
            add("different", "Other work", "first.md")
        with self.assertRaisesRegex(ValueError, "different summary"):
            add("csv-encoding", "Changed summary", "first.md")
        with self.assertRaisesRegex(ValueError, "repository-relative"):
            add("outside", "Other work", "../first.md")
        self.assertEqual(path.read_bytes(), before)

        target = records.BACKLOG.parent / "encoding.md"
        (self.root / target).write_text(
            "# CSV encoding\n\n**Status:** draft | **Updated:** 2026-11-25T10:00:00Z\n"
            "**Authors:** Agent (Model) | **Created:** 2026-11-25T10:00:00Z\n"
            "**Verified by:** — | **Verified:** — | **Verification:** pending\n"
            "**Verified hash:** —\n**Implementation verified by:** — | **Implementation verified:** —\n\n"
            "[Backlog](BACKLOG.md#csv-encoding)\n"
        )
        index = self.root / target.parent / "README.md"
        index.write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"
            "| [encoding](encoding.md) | draft | Agent (Model) | — | Encodings |\n"
        )
        self.assertIn(
            "PLANNED", records.promote(self.root, "csv-encoding", target, "fixture promote")
        )
        item = records.parse_backlog(path.read_bytes())["csv-encoding"]
        self.assertEqual(item.plan, "encoding.md")
        self.assertEqual(item.sources, ("first.md", "second.md"))
        self.assertIn("NOOP", records.promote(self.root, "csv-encoding", target, "fixture promote"))

    POINTER = (
        "This backlog is frozen. Deferred work is tracked in [issues labelled deferred]"
        "(https://github.com/<owner>/<repo>/issues?q=label%3Adeferred).\n"
    )

    def freeze(self, data):
        marker = b"<!-- backlog-format: 1 -->\n"
        return data.replace(marker, marker + b"\n" + self.POINTER.encode())

    def test_frozen_preamble_parses_only_between_marker_and_first_section(self):
        unfrozen = records.render_backlog({})
        self.assertIsNone(records.frozen_backlog(None))
        self.assertIsNone(records.frozen_backlog(unfrozen))
        frozen = self.freeze(unfrozen)
        self.assertEqual(frozen.decode().splitlines()[4], self.POINTER.strip())
        self.assertEqual(
            records.frozen_backlog(frozen),
            "https://github.com/<owner>/<repo>/issues?q=label%3Adeferred",
        )
        self.assertEqual(records.parse_backlog(frozen), {})
        self.assertEqual(records.parse_backlog(unfrozen), records.parse_backlog(frozen))
        first = (self.POINTER + "\n").encode() + unfrozen
        with self.assertRaisesRegex(ValueError, "Expected a version 1 backlog"):
            records.parse_backlog(first)
        inside = unfrozen.replace(
            b"## Deferred\n\n", b"## Deferred\n\n" + self.POINTER.encode() + b"\n"
        )
        with self.assertRaisesRegex(ValueError, "Malformed backlog table"):
            records.parse_backlog(inside)

    def test_frozen_backlog_refuses_changes_and_keeps_noops(self):
        add = lambda key, summary, source: records.put_backlog(
            self.root, key, summary, [source], "fixture add"
        )
        add("csv-encoding", "Future input encoding", "first.md")
        path = self.root / records.BACKLOG
        path.write_bytes(self.freeze(path.read_bytes()))
        frozen = path.read_bytes()
        refusal = "Backlog is frozen; record deferred work as an issue: https://github.com/"
        with self.assertRaisesRegex(ValueError, refusal):
            add("new-key", "Other work", "second.md")
        with self.assertRaisesRegex(ValueError, refusal):
            add("csv-encoding", "Future input encoding", "second.md")
        self.assertEqual(path.read_bytes(), frozen)
        self.assertEqual(
            add("csv-encoding", "Future input encoding", "first.md"), "NOOP: csv-encoding"
        )
        self.assertEqual(path.read_bytes(), frozen)

        target = records.BACKLOG.parent / "encoding.md"
        (self.root / target).write_text(
            "# CSV encoding\n\n**Status:** draft | **Updated:** 2026-11-25T10:00:00Z\n"
            "**Authors:** Agent (Model) | **Created:** 2026-11-25T10:00:00Z\n"
            "**Verified by:** — | **Verified:** — | **Verification:** pending\n"
            "**Verified hash:** —\n**Implementation verified by:** — | **Implementation verified:** —\n\n"
            "[Backlog](BACKLOG.md#csv-encoding)\n"
        )
        (self.root / target.parent / "README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"
            "| [encoding](encoding.md) | draft | Agent (Model) | — | Encodings |\n"
        )
        with self.assertRaisesRegex(ValueError, refusal):
            records.promote(self.root, "csv-encoding", target, "fixture promote")
        self.assertEqual(path.read_bytes(), frozen)

        # A recorded promotion stays a no-op once frozen.
        path.write_bytes(records.render_backlog(records.parse_backlog(frozen)))
        records.promote(self.root, "csv-encoding", target, "fixture promote")
        planned = self.freeze(path.read_bytes())
        path.write_bytes(planned)
        self.assertEqual(
            records.promote(self.root, "csv-encoding", target, "fixture promote"),
            "NOOP: csv-encoding",
        )
        self.assertEqual(path.read_bytes(), planned)

        previous = Path.cwd()
        output = io.StringIO()
        os.chdir(self.root)
        try:
            with (
                patch.object(sys, "argv", ["plan_records.py", "backlog-list", "--all"]),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(records.main(), 0)
        finally:
            os.chdir(previous)
        self.assertIn("csv-encoding", output.getvalue())
        self.assertEqual(path.read_bytes(), planned)

    def test_format_markers_and_receipts(self):
        path = Path("specification/requests/2026-01-01-csv.md")
        receiver = "<!-- request-intake-format: 2 -->\n"
        header = "# CSV\n<!-- request-body-format: 2 -->\n"
        self.assertEqual(requests.body_version("# Legacy\n", receiver, path), 1)
        self.assertEqual(requests.body_version(header, receiver, path), 2)
        for body, config in ((header, ""), (header + header, receiver), (header, receiver * 2)):
            with self.assertRaises(ValueError):
                requests.body_version(body, config, path)
        receipt = path.parent / "receipts" / path.name
        text = requests.receipt(
            receipt, path, "planned", "refs/heads/session/example", "active"
        ).decode()
        self.assertEqual(requests.parse_receipt(receipt, text)["body"], "../2026-01-01-csv.md")
        archived = path.parent / "archive" / path.name
        legacy = requests.receipt(path, archived, "declined", None, "archived", "Deferred").decode()
        self.assertEqual(requests.parse_receipt(path, legacy)["body"], "archive/2026-01-01-csv.md")
        with self.assertRaisesRegex(ValueError, "targets disagree"):
            requests.parse_receipt(
                path, legacy.replace("[Request body](archive/", "[Request body](../archive/")
            )

    def test_inventory_covers_v2_labels_and_hashes(self):
        path = Path("specification/requests/2026-01-01-csv.md")
        body = (
            "# CSV\n<!-- request-body-format: 2 -->\n\n**Status:** planned\n"
            "**Upstream plan:** [CSV](../plans/csv-reader.md)\n\n## Capability needed\n\n"
            "- **Q1:** Read UTF-8 CSV\n- **Q2:** Read UTF-16 CSV\n"
            "- **Q3:** Diagnose invalid rows\n- **Q4:** Choose delimiter\n\n"
        )
        inventory = {
            "schema": 1,
            "owners": ["csv-reader", "stream-errors"],
            "items": [
                {
                    "item": "Q1",
                    "passage": "Read UTF-8 CSV",
                    "state": "delivered",
                    "evidence": ["tests/reader.py"],
                },
                {
                    "item": "Q2",
                    "passage": "Read UTF-16 CSV",
                    "state": "deferred",
                    "key": "csv-encoding",
                    "reason": "Deferred",
                    "source": "web-ml:request/2026-01-01-csv#Q2",
                },
                {
                    "item": "Q3",
                    "passage": "Diagnose invalid rows",
                    "state": "planned",
                    "owners": ["stream-errors"],
                },
                {
                    "item": "Q4",
                    "passage": "Choose delimiter",
                    "state": "needs-decision",
                    "owner": "maintainer",
                    "question": "Which delimiter?",
                    "human": "specification/HUMAN.md#delimiter",
                },
            ],
        }
        source, evidence = requests.attestation_digests(body, inventory)
        inventory["attestation"] = {
            "complete": True,
            "reviewer": "Agent (Model)",
            "utc": "2026-11-25T10:00:00Z",
            "body_sha256": source,
            "inventory_sha256": evidence,
        }
        text = body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n"
        self.assertEqual(requests.validate_inventory(text, path, 2), inventory)
        self.assertEqual(
            requests.validate_inventory(
                text.replace("plans/csv-reader", "plans/archive/csv-reader"), path, 2
            ),
            inventory,
        )
        with self.assertRaisesRegex(ValueError, "attestation does not match"):
            requests.validate_inventory(text.replace("Which delimiter?", "Which tab?"), path, 2)
        with self.assertRaisesRegex(ValueError, "labels do not match"):
            requests.validate_inventory(text.replace("**Q4:**", "**Q5:**"), path, 2)
