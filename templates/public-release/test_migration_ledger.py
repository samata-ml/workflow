"""Exercise the migration ledger checker and planner against the synthetic fixture."""

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import migration_ledger as ledger

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "fixtures" / "migration"
SCRIPT = HERE / "migration_ledger.py"
LEGACY = "example-org/legacy-hub"
PUBLIC = "example-org/public-repo"
OTHER = "example-org/other-repo"
# Negative-case literals are built at run time so the release scan never sees them.
COMMIT_TEXT = "see " + "example-org/public-repo" + "@" + "0123456789abcdef0123"
HOME_TEXT = "see " + "/".join(["", "home", "someone", "notes.md"])
PRIVATE_LINK = "https://" + "github" + ".com/" + LEGACY + "/issues/1"


class LedgerTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        shutil.copytree(FIXTURE, self.work / "migration")
        self.base = self.work / "migration"
        self.roots = {LEGACY: self.base / "legacy", PUBLIC: self.base / "public"}
        self.data = json.loads((FIXTURE / "ledger.json").read_text())
        self.existing = json.loads((FIXTURE / "existing-issues.json").read_text())

    def record(self, source_key):
        return next(r for r in self.data["records"] if r["source_key"] == source_key)

    def reasons(self, roots=None):
        found = ledger.validate(self.data, self.roots if roots is None else roots)
        return [f"{source}: {reason}" for source, reason in found]

    def assertFails(self, expected, roots=None):
        reasons = self.reasons(roots)
        self.assertTrue(
            any(expected in reason for reason in reasons), f"{expected!r} not in {reasons}"
        )


class CheckTests(LedgerTestCase):
    def test_fixture_is_clean_and_covers_every_live_item(self):
        self.assertEqual(self.reasons(), [])
        kinds = {(r["kind"], r["disposition"]) for r in self.data["records"]}
        for pair in (
            ("backlog", "issue"),
            ("action", "issue"),
            ("action", "private retention"),
            ("list-item", "discussion"),
            ("plan", "transferred"),
            ("plan", "private retention"),
            ("request", "issue"),
            ("request", "deferred"),
        ):
            self.assertIn(pair, kinds)
        # The completed human-queue entry has no record of its own.
        human = (self.roots[LEGACY] / "specification/HUMAN.md").read_text()
        self.assertIn("[x]", human)
        self.assertEqual(sum(1 for r in self.data["records"] if "HUMAN" in r["source_key"]), 0)

    def test_missing_disposition_and_duplicate_source(self):
        del self.record("legacy/todo-idea")["disposition"]
        self.assertFails("legacy/todo-idea: missing disposition")
        self.setUp()
        self.data["records"].append(copy.deepcopy(self.record("legacy/todo-idea")))
        self.assertFails("duplicate source_key")

    def test_disposition_pairs_and_private_rules(self):
        cases = [
            ("legacy/shared-key", {"disposition": "discussion"}, "not valid for kind backlog"),
            ("legacy/action-public", {"private": True}, "private record cannot take"),
            ("legacy/action-private", {"private": False}, "requires private: true"),
            ("legacy/carried-plan", {"disposition": "issue"}, "not valid for kind plan"),
            (
                "legacy/receiver-request",
                {"disposition": "discussion"},
                "not valid for kind request",
            ),
            ("legacy/todo-idea", {"disposition": "private retention"}, "requires private: true"),
        ]
        for source, change, expected in cases:
            with self.subTest(source=source, change=change):
                self.setUp()
                self.record(source).update(change)
                self.assertFails(expected)

    def test_private_is_required_and_boolean(self):
        del self.record("legacy/todo-idea")["private"]
        self.assertFails("private must be a boolean")

    def test_deferred_request_must_name_a_backlog_record_of_its_owner(self):
        request = self.record("legacy/deferred-request")
        request["deferred_to"] = "legacy/action-public"
        self.assertFails("deferred_to must name a backlog record of the same owner")
        request["deferred_to"] = "legacy/shared-key"  # a backlog record, but another owner
        self.assertFails("deferred_to must name a backlog record of the same owner")
        request["deferred_to"] = "missing"
        self.assertFails("deferred_to must name a backlog record of the same owner")

    def test_request_outcomes_need_receiver_decision_and_no_url(self):
        request = self.record("legacy/deferred-request")
        request["private_sources"] = []
        self.assertFails("needs a private_sources citation")
        self.setUp()
        self.record("legacy/deferred-request")["url"] = f"https://github.com/{PUBLIC}/issues/9"
        self.assertFails("url is for issue and discussion records only")

    def test_key_rules(self):
        self.record("legacy/todo-idea")["key"] = "idea"
        self.assertFails("key is for issue records only")
        self.setUp()
        self.record("public/shared-key")["key"] = "Bad_Key"
        self.assertFails("needs a key matching")
        self.setUp()
        self.record("legacy/shared-key")["owner"] = PUBLIC
        self.assertFails(f"duplicate key shared-key for {PUBLIC}")
        self.setUp()
        # The same key under two owners is allowed, as the fixture itself shows.
        self.assertEqual(
            self.record("legacy/shared-key")["key"], self.record("public/shared-key")["key"]
        )
        self.assertEqual(self.reasons(), [])

    def test_issue_body_needs_its_key_line(self):
        self.record("public/shared-key")["public_body"] = "No key line here."
        self.assertFails("lacks its Key: shared-key line")

    def test_public_text_is_free_of_private_references(self):
        for text, expected in (
            (COMMIT_TEXT, "repo@sha citation"),
            (HOME_TEXT, "absolute or home path"),
            (PRIVATE_LINK, f"private repository {LEGACY}"),
        ):
            with self.subTest(expected=expected):
                self.setUp()
                record = self.record("public/shared-key")
                record["public_body"] += "\n" + text
                self.assertFails(expected)
        self.setUp()
        self.record("legacy/todo-idea")["public_title"] = COMMIT_TEXT
        self.assertFails("repo@sha citation")

    def test_protected_citations(self):
        record = self.record("legacy/legacy-consumer-plan")
        record["protected"] = [f"{LEGACY}:specification/HUMAN.md#missing-anchor"]
        self.assertFails("unresolved protected citation")
        record["protected"] = [f"{LEGACY}:specification/absent.md#rehearsal-done"]
        self.assertFails("unresolved protected citation")
        record["protected"] = ["specification/HUMAN.md#rehearsal-done"]
        self.assertFails("unqualified protected citation")
        record["protected"] = [f"{LEGACY}:../outside.md#x"]
        self.assertFails("unresolved protected citation")
        record["protected"] = [f"{LEGACY}:specification/HUMAN.md#rehearsal-done"]
        self.assertEqual(self.reasons(), [])
        self.assertFails(f"no checkout for {LEGACY}", roots={PUBLIC: self.roots[PUBLIC]})

    def test_same_key_resolves_in_each_repository_checkout(self):
        for repository in (LEGACY, PUBLIC):
            text = (self.roots[repository] / "specification/plans/BACKLOG.md").read_text()
            self.assertIn('<a id="shared-key"></a>', text)
        text = "# Title\n\n## Heading with Punctuation!\n"
        self.assertEqual(ledger.anchors(text), {"title", "heading-with-punctuation"})

    def test_pointer_sentence_leaves_completed_entry_and_citation_intact(self):
        path = self.roots[LEGACY] / "specification/HUMAN.md"
        before = path.read_text()
        entry = next(line for line in before.splitlines() if line.startswith("- [x]"))
        pointer = (
            "New public maintainer actions are tracked in [issues labelled maintainer-action]"
            f"(https://github.com/{LEGACY.split('/')[0]}/repo/issues?q=label%3Amaintainer-action).\n"
            "This file keeps only private actions.\n"
        )
        heading, rest = before.split("\n\n", 1)
        path.write_text(heading + "\n\n" + pointer + "\n" + rest)
        after = path.read_text().splitlines()
        self.assertIn(entry, after)
        self.assertEqual(after.count(entry), 1)
        self.assertEqual(self.reasons(), [])
        retained = self.record("legacy/legacy-consumer-plan")["protected"]
        self.assertIn(f"{LEGACY}:specification/HUMAN.md#rehearsal-done", retained)


class PlanTests(LedgerTestCase):
    def plan(self, existing=None):
        return ledger.plan_lines(self.data, self.existing if existing is None else existing)

    def test_recorded_url_existing_issue_and_other_repository(self):
        lines, errors = self.plan()
        self.assertEqual(errors, [])
        self.assertEqual(
            lines,
            [
                f"create {OTHER} shared-key",
                f"reuse https://github.com/{PUBLIC}/issues/12",
                f"create {PUBLIC} publish-release-notes",
                f"reuse https://github.com/{PUBLIC}/issues/41",
            ],
        )
        # The same key in an issue of another repository is never reused.
        self.assertNotIn(f"reuse https://github.com/example-org/elsewhere/issues/7", lines)
        self.record("legacy/shared-key")["url"] = f"https://github.com/{OTHER}/issues/3"
        lines, _ = self.plan()
        self.assertEqual(lines[0], f"reuse https://github.com/{OTHER}/issues/3")

    def test_owner_comparison_is_case_insensitive_and_keys_are_exact(self):
        existing = [
            {
                "number": 5,
                "url": "https://github.com/Example-Org/Public-Repo/issues/5",
                "body": "Key: publish-release-notes-extra",
            },
            {
                "number": 6,
                "url": "https://github.com/Example-Org/Public-Repo/issues/6",
                "body": "text\nKey: publish-release-notes\nmore",
            },
        ]
        lines, _ = self.plan(existing)
        self.assertIn("reuse https://github.com/Example-Org/Public-Repo/issues/6", lines)

    def test_legacy_request_reuses_receiver_issue_on_retry(self):
        lines, _ = self.plan()
        url = f"https://github.com/{PUBLIC}/issues/41"
        self.assertEqual(lines.count(f"reuse {url}"), 1)
        legacy_plan = (self.roots[LEGACY] / "specification/plans/legacy-consumer.md").read_text()
        self.assertIn(url, legacy_plan)
        self.record("legacy/receiver-request")["url"] = url
        retry, _ = self.plan([])
        self.assertEqual(retry.count(f"reuse {url}"), 1)
        self.assertEqual(retry.count(f"create {PUBLIC} receiver-capability"), 0)

    def test_creates_once_per_owner_and_key(self):
        duplicate = copy.deepcopy(self.record("legacy/action-public"))
        duplicate["source_key"] = "legacy/action-public-again"
        self.data["records"].append(duplicate)
        lines, errors = self.plan()
        self.assertEqual(
            sum(line.startswith(f"create {PUBLIC} publish-release-notes") for line in lines), 1
        )
        self.assertEqual(len(errors), 1)
        # A different owner with the same key is a separate creation.
        duplicate["owner"] = "example-org/third-repo"
        lines, errors = self.plan()
        self.assertEqual(errors, [])
        self.assertIn("create example-org/third-repo publish-release-notes", lines)


class CommandLineTests(LedgerTestCase):
    def run_cli(self, *argv):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *argv], capture_output=True, text=True, timeout=60
        )

    def check_args(self, path):
        return [
            "check",
            str(path),
            "--root",
            f"{LEGACY}={self.roots[LEGACY]}",
            "--root",
            f"{PUBLIC}={self.roots[PUBLIC]}",
        ]

    def test_help_exits_zero(self):
        for argv in (["--help"], ["check", "--help"], ["plan", "--help"]):
            with self.subTest(argv=argv):
                result = self.run_cli(*argv)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage", result.stdout)

    def test_fixture_passes_and_plans(self):
        result = self.run_cli(*self.check_args(self.base / "ledger.json"))
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        planned = self.run_cli(
            "plan",
            str(self.base / "ledger.json"),
            "--existing",
            str(self.base / "existing-issues.json"),
        )
        self.assertEqual(planned.returncode, 0, planned.stderr)
        self.assertEqual(
            planned.stdout.splitlines()[0], f"create {OTHER} shared-key", planned.stdout
        )

    def test_failing_ledger_exits_one_with_fail_lines(self):
        self.record("legacy/todo-idea")["private"] = True
        path = self.work / "bad.json"
        path.write_text(json.dumps(self.data))
        result = self.run_cli(*self.check_args(path))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertRegex(result.stdout, r"(?m)^FAIL legacy/todo-idea: ")

    def test_usage_errors_exit_two(self):
        base = self.check_args(self.base / "ledger.json")
        cases = {
            "malformed root": ["check", str(self.base / "ledger.json"), "--root", "no-separator"],
            "missing checkout": [
                "check",
                str(self.base / "ledger.json"),
                "--root",
                f"{LEGACY}={self.work / 'absent'}",
            ],
            "missing ledger": ["check", str(self.work / "absent.json")],
            "no command": [],
            "plan missing ledger": ["plan", str(self.work / "absent.json")],
        }
        for name, argv in cases.items():
            with self.subTest(name=name):
                result = self.run_cli(*argv)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertTrue(result.stderr)
        unreadable = self.work / "garbage.json"
        unreadable.write_text("{not json")
        self.assertEqual(self.run_cli(*self.check_args(unreadable)).returncode, 2)
        self.assertEqual(self.run_cli(*base).returncode, 0)


if __name__ == "__main__":
    unittest.main()
