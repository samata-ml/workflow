"""Independent Git fixtures for standalone-fix provenance."""

import builtins
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import close_plan
import fix_provenance as provenance
import plan_records
import request_records
import review_gate as review
import task_gate
from test_close_plan import plan, primary_node_modules

WORKFLOW_ROOT = Path(__file__).resolve().parents[3]


def link_fixture_prettier(workflow_root):
    node_modules = workflow_root / "node_modules"
    if not (node_modules / ".bin/prettier").is_file():
        node_modules = primary_node_modules(workflow_root)
    if not (node_modules / ".bin/prettier").is_file():
        raise AssertionError("Pinned Prettier is required: install repository dependencies")
    Path("node_modules").symlink_to(node_modules, target_is_directory=True)
    return node_modules


def publish_concurrently(path, payload, barrier, results):
    barrier.wait(timeout=10)
    try:
        provenance.published(path, payload)
        results.put("ok")
    except ValueError:
        results.put("refused")


class FixProvenanceTests(unittest.TestCase):
    def git(self, *args):
        return subprocess.run(
            ["git", *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.tmp.name)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Fixture")
        Path(".gitignore").write_text("/.agent-workflow/\n")
        Path("specification/plans").mkdir(parents=True)
        self.path = Path("specification/plans/fixture.md")
        content = plan()
        if self._testMethodName in {
            "test_replacement_criterion_must_match_rejected_criterion",
            "test_subject_exception_scope_maps_exact_paths_and_criteria",
        }:
            content = content.replace("  - [ ] Done\n", "  - [ ] Done\n  - [x] Another criterion\n")
        self.path.write_text(content)
        Path("specification/plans/README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| [fixture](fixture.md) | draft | Author (Model) | — | fixture |\n"
        )
        self.git("add", "--", ".gitignore", "specification")
        self.git("commit", "-m", "import")
        self.git("switch", "-c", "plan/fixture")
        review.record(self.path, "submit", "Author", "Model", "")
        review.record(self.path, "approve", "Reviewer", "Model", "reviewed")
        content = (
            self.path.read_text()
            .replace("- [ ] Done", "- [x] Done")
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
        )
        self.path.write_text(content)
        with patch(
            "sys.argv",
            [
                "task_gate",
                str(self.path),
                "--mark-implemented",
                "--agent",
                "Builder",
                "--model",
                "Model",
            ],
        ):
            self.assertEqual(task_gate.main(), 0)
        self.git("add", "--", "specification")
        self.git("commit", "-m", "fixture T1: implement")
        self.git("switch", "-c", "session/fix")
        Path("example.txt").write_text("fixed\n")
        self.git("add", "--", "example.txt")
        self.git("commit", "-m", "fix: example")
        self.fix = self.git("rev-parse", "HEAD")
        self.main = self.git("rev-parse", "main")
        self.fp = review.metadata(self.path.read_text())["digest"]

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def authorize(self, supersede=()):
        return provenance.authorise(
            self.path,
            self.fix,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/fix",
            "repair criterion",
            "T1:1",
            list(supersede),
        )

    def commit_record(self, path):
        self.git("add", "--", path)
        action = "attest" if path.endswith(".attestation") else "record"
        self.git("commit", "-m", f"fixture review: {action} authorised fix")

    def attest(self, path):
        digest = Path(path).stem
        self.git("switch", "-c", "session/auditor")
        return provenance.attest(
            self.path, self.fix, digest, "Reviewer", "Model", "refs/heads/session/auditor"
        )

    def replacement_fixture(self, criterion="T1:1"):
        old = self.authorize()
        self.commit_record(old)
        self.git("switch", "-c", "session/replacement-author")
        Path("replacement.txt").write_text("replacement\n")
        self.git("add", "--", "replacement.txt")
        self.git("commit", "-m", "fix: replacement")
        replacement = self.git("rev-parse", "HEAD")
        record = provenance.authorise(
            self.path,
            replacement,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/replacement-author",
            "replacement",
            criterion,
            [],
        )
        self.commit_record(record)
        return replacement, record

    def inherited_record(self, category="preparation", supersede=(), sessions=()):
        return provenance.record_inherited(
            self.path,
            self.fix,
            self.git("rev-parse", "main"),
            self.fp,
            "Maintainer",
            category,
            "Earlier work",
            self.main,
            ".gitignore",
            1,
            ["Earlier contributor"],
            list(sessions),
            "The source identifies the work; this plan consumes it; historical ref unavailable.",
            list(supersede),
        )

    def inherited_attest(
        self,
        record,
        session="refs/heads/session/inherited-review",
        independence="I did not contribute; authorship and source were reviewed.",
    ):
        return provenance.attest_inherited(
            self.path,
            self.fix,
            Path(record).stem,
            "Reviewer",
            "Model",
            session,
            independence,
            ["bun run focused"],
            "PASS focused verification",
        )

    def commit_inherited(self, path, action):
        self.git("add", "--", path)
        self.git("commit", "-m", f"fixture review: {action} inherited commit")

    def test_inherited_categories_and_independent_attestation(self):
        for category in ("preparation", "dependency", "shared"):
            with self.subTest(category=category):
                self.tearDown()
                self.setUp()
                record = self.inherited_record(category, sessions=["refs/heads/session/fix"])
                self.commit_inherited(record, "record")
                with self.assertRaisesRegex(ValueError, "independent"):
                    self.inherited_attest(record, "refs/heads/session/fix")
                self.git("switch", "-c", "session/inherited-review")
                with self.assertRaisesRegex(ValueError, "independence"):
                    self.inherited_attest(record, independence=" ")
                with self.assertRaisesRegex(ValueError, "verifier"):
                    provenance.check_subject_exceptions(self.path, "HEAD")
                attestation = self.inherited_attest(record)
                self.commit_inherited(attestation, "attest")
                self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
                self.assertEqual(close_plan.commit_errors(self.path), [])
                data = json.loads(Path(attestation).read_bytes())
                self.assertIn("did not contribute", data["independence"])
                self.assertEqual(json.loads(Path(record).read_bytes())["category"], category)

    def test_inherited_tampering_overlap_and_own_work_refuse(self):
        with self.assertRaises(ValueError):
            provenance.record_inherited(
                self.path,
                "0" * len(self.fix),
                self.main,
                self.fp,
                "Maintainer",
                "preparation",
                "Owner",
                self.main,
                ".gitignore",
                1,
                ["Contributor"],
                [],
                "reason",
                [],
            )
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            provenance.record_inherited(
                self.path,
                self.fix,
                self.main,
                "sha256:" + "0" * 64,
                "Maintainer",
                "preparation",
                "Owner",
                self.main,
                ".gitignore",
                1,
                ["Contributor"],
                [],
                "reason",
                [],
            )
        with self.assertRaisesRegex(ValueError, "ineligible"):
            provenance.record_inherited(
                self.path,
                self.git("rev-parse", "HEAD^"),
                self.main,
                self.fp,
                "Maintainer",
                "dependency",
                "Owner",
                self.main,
                ".gitignore",
                1,
                ["Contributor"],
                [],
                "reason",
                [],
            )
        with self.assertRaisesRegex(ValueError, "Source"):
            provenance.record_inherited(
                self.path,
                self.fix,
                self.main,
                self.fp,
                "Maintainer",
                "shared",
                "Owner",
                self.main,
                "missing",
                1,
                ["Contributor"],
                [],
                "reason",
                [],
            )
        record = self.inherited_record()
        self.commit_inherited(record, "record")
        with self.assertRaisesRegex(ValueError, "inherited"):
            self.authorize()
        self.git("switch", "-c", "session/inherited-review")
        attestation = self.inherited_attest(record)
        self.commit_inherited(attestation, "attest")
        value = json.loads(Path(attestation).read_bytes())
        value["independence"] = " "
        Path(attestation).write_bytes(provenance.canonical(value) + b"\n")
        self.git("add", "--", attestation)
        self.git("commit", "-m", "fixture review: tamper evidence")
        with self.assertRaises(ValueError):
            provenance.check_subject_exceptions(self.path, "HEAD")

    def test_inherited_renewal_after_main_change_and_neutral_progress(self):
        record = self.inherited_record()
        self.commit_inherited(record, "record")
        self.git("switch", "-c", "session/inherited-review")
        attestation = self.inherited_attest(record)
        self.commit_inherited(attestation, "attest")
        self.path.write_text(self.path.read_text().replace("| Done |", "| Done and checked |"))
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: add progress")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.git("switch", "main")
        Path("base.txt").write_text("new base\n")
        self.git("add", "--", "base.txt")
        self.git("commit", "-m", "base advance")
        self.git("switch", "session/fix")
        self.git("merge", "--no-edit", "session/inherited-review")
        with self.assertRaisesRegex(ValueError, "stale main"):
            provenance.check_subject_exceptions(self.path, "HEAD")
        with self.assertRaisesRegex(ValueError, "supersede"):
            self.inherited_record()
        renewed = self.inherited_record(supersede=[Path(record).stem])
        self.commit_inherited(renewed, "record")
        with self.assertRaisesRegex(ValueError, "verifier"):
            provenance.check_subject_exceptions(self.path, "HEAD")
        self.git("switch", "-c", "session/inherited-renewal-review")
        new_attestation = self.inherited_attest(
            renewed, "refs/heads/session/inherited-renewal-review"
        )
        self.commit_inherited(new_attestation, "attest")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_inherited_preparation_can_edit_plan_wording(self):
        original = self.path.read_text()
        self.path.write_text(original.replace("Goal.", "Earlier prepared goal."))
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "prepare: draft plan input")
        self.fix = self.git("rev-parse", "HEAD")
        self.path.write_text(original)
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: restore approved wording")
        record = self.inherited_record()
        self.commit_inherited(record, "record")
        self.git("switch", "-c", "session/inherited-review")
        attestation = self.inherited_attest(record)
        self.commit_inherited(attestation, "attest")
        self.assertIn(self.fix, provenance.check_subject_exceptions(self.path, "main"))

    def test_inherited_independence_is_checked_in_committed_evidence(self):
        for case in ("blank", "absent"):
            with self.subTest(case=case):
                self.tearDown()
                self.setUp()
                record = self.inherited_record(sessions=["refs/heads/session/contributor"])
                self.commit_inherited(record, "record")
                self.git("switch", "-c", "session/contributor")
                with self.assertRaisesRegex(ValueError, "independent"):
                    self.inherited_attest(record, "refs/heads/session/contributor")
                self.git("switch", "-c", "session/inherited-review")
                attestation = self.inherited_attest(record)
                value = json.loads(Path(attestation).read_bytes())
                if case == "blank":
                    value["independence"] = " "
                else:
                    del value["independence"]
                Path(attestation).write_bytes(provenance.canonical(value) + b"\n")
                self.commit_inherited(attestation, "attest")
                with self.assertRaises(ValueError) as error:
                    provenance.check_subject_exceptions(self.path, "HEAD")
                self.assertIn(self.fix, str(error.exception))
                self.assertIn("inherited-attestation", str(error.exception))
                self.assertIn("verifier", str(error.exception))

    def test_inherited_source_pin_requires_exact_commit_not_annotated_tag(self):
        self.git("tag", "-a", "source-tag", self.main, "-m", "source")
        tag = self.git("rev-parse", "source-tag")
        with self.assertRaises(ValueError) as error:
            provenance.record_inherited(
                self.path,
                self.fix,
                self.main,
                self.fp,
                "Maintainer",
                "preparation",
                "Owner",
                tag,
                ".gitignore",
                1,
                ["Contributor"],
                [],
                "reason",
                [],
            )
        self.assertIn(self.fix, str(error.exception))
        self.assertIn("ownership source must be an exact commit object", str(error.exception))
        self.assertIn("maintainer", str(error.exception))
        record = Path(self.inherited_record())
        value = json.loads(record.read_bytes())
        value["source_commit"] = tag
        payload = provenance.canonical(value)
        forged = record.with_name(provenance.sha(payload) + ".inherited")
        record.rename(forged)
        forged.write_bytes(payload + b"\n")
        self.commit_inherited(str(forged), "record")
        with self.assertRaises(ValueError) as error:
            provenance.check_subject_exceptions(self.path, "HEAD")
        self.assertIn(self.fix, str(error.exception))
        self.assertIn("ownership source must be an exact commit object", str(error.exception))
        self.assertIn("maintainer", str(error.exception))

    def test_inherited_historical_main_pin_requires_exact_commit(self):
        for case in ("renewed", "retired"):
            for kind in ("missing", "blob"):
                with self.subTest(case=case, kind=kind):
                    self.tearDown()
                    self.setUp()
                    record = Path(self.inherited_record())
                    value = json.loads(record.read_bytes())
                    value["main_oid"] = (
                        "0" * len(self.main)
                        if kind == "missing"
                        else self.git("rev-parse", f"{self.main}:.gitignore")
                    )
                    payload = provenance.canonical(value)
                    forged = record.with_name(provenance.sha(payload) + ".inherited")
                    record.rename(forged)
                    forged.write_bytes(payload + b"\n")
                    self.commit_inherited(str(forged), "record")
                    if case == "renewed":
                        provenance.clear_caches()
                        decisions, attestations = provenance.inherited_snapshot(
                            "HEAD", self.path.stem, self.fix
                        )
                        renewed = dict(value)
                        renewed["main_oid"] = self.main
                        renewed["observed_origins"] = provenance.prerequisite_entries(
                            decisions, attestations
                        )
                        renewed["supersedes"] = provenance.prerequisite_entries(
                            decisions, attestations, provenance.prerequisite_heads(decisions)
                        )
                        data = provenance.canonical(renewed)
                        newer = forged.with_name(provenance.sha(data) + ".inherited")
                        newer.write_bytes(data + b"\n")
                        self.commit_inherited(str(newer), "record")
                    else:
                        self.git("branch", "-f", "main", "HEAD")
                    with self.assertRaises(ValueError) as error:
                        provenance.check_subject_exceptions(self.path, "HEAD")
                    self.assertIn(self.fix, str(error.exception))
                    self.assertIn("main pin must be an exact commit object", str(error.exception))
                    self.assertIn("maintainer", str(error.exception))

    def test_inherited_forged_source_is_rejected_at_origin(self):
        record = Path(self.inherited_record())
        value = json.loads(record.read_bytes())
        value["source_text"] = "substituted source"
        payload = provenance.canonical(value)
        forged = record.with_name(provenance.sha(payload) + ".inherited")
        record.rename(forged)
        forged.write_bytes(payload + b"\n")
        self.commit_inherited(str(forged), "record")
        with self.assertRaisesRegex(ValueError, "ownership source"):
            provenance.check_subject_exceptions(self.path, "HEAD")

    def test_inherited_malformed_overlapping_evidence_names_candidate_and_actor(self):
        record = self.inherited_record()
        self.commit_inherited(record, "record")
        self.git("switch", "-c", "session/inherited-review")
        attestation = self.inherited_attest(record)
        self.commit_inherited(attestation, "attest")
        bad = Path(record).with_name("0" * 64 + ".record")
        bad.write_bytes(b"not JSON\n")
        self.git("add", "--", str(bad))
        self.git("commit", "-m", "fixture review: record authorised fix")
        with self.assertRaises(ValueError) as error:
            provenance.check_subject_exceptions(self.path, "HEAD")
        self.assertIn(self.fix, str(error.exception))
        self.assertIn("Invalid UTF-8 JSON", str(error.exception))
        self.assertIn("maintainer", str(error.exception))

    def test_inherited_source_must_be_a_regular_tracked_file(self):
        Path("source-link").symlink_to("example.txt")
        self.git("add", "--", "source-link")
        self.git("commit", "-m", "fixture review: add source link")
        with self.assertRaisesRegex(ValueError, "regular tracked file"):
            provenance.record_inherited(
                self.path,
                self.fix,
                self.main,
                self.fp,
                "Maintainer",
                "shared",
                "Owner",
                self.git("rev-parse", "HEAD"),
                "source-link",
                1,
                ["Contributor"],
                [],
                "reason",
                [],
            )

    def test_inherited_substituted_commit_is_rejected(self):
        record = Path(self.inherited_record())
        value = json.loads(record.read_bytes())
        value["fix_oid"] = self.git("rev-parse", "HEAD^")
        payload = provenance.canonical(value)
        forged = record.with_name(provenance.sha(payload) + ".inherited")
        record.rename(forged)
        forged.write_bytes(payload + b"\n")
        self.commit_inherited(str(forged), "record")
        with self.assertRaisesRegex(ValueError, "mismatched"):
            provenance.check_subject_exceptions(self.path, "HEAD")

    def test_inherited_attestation_checked_parent_is_verified(self):
        record = self.inherited_record()
        self.commit_inherited(record, "record")
        self.git("switch", "-c", "session/inherited-review")
        attestation = self.inherited_attest(record)
        value = json.loads(Path(attestation).read_bytes())
        value["checked_head"] = self.main
        Path(attestation).write_bytes(provenance.canonical(value) + b"\n")
        self.commit_inherited(attestation, "attest")
        with self.assertRaisesRegex(ValueError, "stale or non-independent"):
            provenance.check_subject_exceptions(self.path, "HEAD")

    def test_inherited_rejects_gate_state_even_with_unrelated_subject(self):
        original = self.path.read_text()
        self.path.write_text(original.replace("**Status:** implemented", "**Status:** ready"))
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "prepare: unrelated subject")
        self.fix = self.git("rev-parse", "HEAD")
        self.path.write_text(original)
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: restore gate")
        with self.assertRaisesRegex(ValueError, "gate evidence"):
            self.inherited_record()

    def test_inherited_rejects_own_request_attestation_and_added_gate_history(self):
        for case in ("request", "request-crlf", "sidecar", "amendment"):
            with self.subTest(case=case):
                self.tearDown()
                self.setUp()
                if case in ("request", "request-crlf"):
                    if case == "request-crlf":
                        self.git("config", "core.autocrlf", "false")
                    request = Path("specification/requests/2026-01-01-fixture.md")
                    request.parent.mkdir(parents=True)
                    body = (
                        "# Request\n\n**Status:** planned\n**Upstream plan:** [Fixture](../plans/fixture.md)\n\n"
                        "## Capability needed\n\nDelivered.\n\n"
                    )
                    inventory = {
                        "schema": 1,
                        "owners": ["fixture"],
                        "items": [
                            {
                                "item": "Q1",
                                "passage": "Delivered.",
                                "state": "delivered",
                                "evidence": ["specification/plans/fixture.md"],
                            }
                        ],
                        "attestation": None,
                    }
                    request.write_text(
                        body
                        + "## Request dispositions\n\n```json\n"
                        + json.dumps(inventory)
                        + "\n```\n"
                    )
                    if case == "request-crlf":
                        request.write_bytes(request.read_bytes().replace(b"\n", b"\r\n"))
                    self.git("add", "--", str(request))
                    self.git("commit", "-m", "fixture review: prepare request")
                    body_hash, items_hash = request_records.attestation_digests(body, inventory)
                    inventory["attestation"] = {
                        "complete": True,
                        "reviewer": "Reviewer (Model)",
                        "utc": "2026-11-25T10:00:00Z",
                        "body_sha256": body_hash,
                        "inventory_sha256": items_hash,
                    }
                    request.write_text(
                        body
                        + "## Request dispositions\n\n```json\n"
                        + json.dumps(inventory)
                        + "\n```\n"
                    )
                    if case == "request-crlf":
                        request.write_bytes(request.read_bytes().replace(b"\n", b"\r\n"))
                    changed = request
                else:
                    changed = Path("specification/plans/history/fixture.md")
                    changed.parent.mkdir(parents=True)
                    text = plan()
                    tail = text[text.index("## Implementation and verification log") :]
                    if case == "sidecar":
                        tail = tail.replace(
                            "## Change log",
                            "| 2026-11-16T00:00:00Z | Reviewer (Model) | approved | reviewed |\n## Change log",
                        )
                    else:
                        tail = tail.replace(
                            "| 2026-11-16T00:00:00Z | T1 | Builder (Model) | Done |\n", ""
                        )
                        tail += "| 2026-11-16T00:00:00Z | Maintainer amendment | authorised correction |\n"
                    changed.write_text(
                        "# History: Fixture\n\n**Plan:** [../fixture.md](../fixture.md)\n\n" + tail
                    )
                self.git("add", "--", str(changed))
                self.git("commit", "-m", "prepare: unrelated subject")
                self.fix = self.git("rev-parse", "HEAD")
                if case == "request-crlf":
                    committed = subprocess.run(
                        ["git", "show", f"{self.fix}:{request}"],
                        check=True,
                        capture_output=True,
                    ).stdout
                    self.assertIn(b"\r\n## Request dispositions\r\n", committed)
                    validated = request_records.validate_inventory(
                        committed.decode("utf-8"), request, 1
                    )
                    self.assertTrue(validated["attestation"]["complete"])
                with self.assertRaisesRegex(ValueError, "gate"):
                    self.inherited_record()
                with patch.object(
                    provenance,
                    "inherited_candidate",
                    return_value=provenance.object_identity(self.fix),
                ):
                    forged = self.inherited_record()
                self.commit_inherited(forged, "record")
                with self.assertRaisesRegex(ValueError, "gate"):
                    provenance.check_subject_exceptions(self.path, "HEAD")

    def test_inherited_allows_separately_owned_dependency_approval(self):
        other = Path("specification/plans/dependency.md")
        other.write_text(plan().replace("# Fixture plan", "# Dependency plan"))
        index = Path("specification/plans/README.md")
        index.write_text(
            index.read_text()
            + "| [dependency](dependency.md) | draft | Author (Model) | — | dependency |\n"
        )
        review.record(other, "submit", "Author", "Model", "")
        review.record(other, "approve", "Reviewer", "Model", "reviewed")
        self.git("add", "--", str(other), str(index))
        self.git("commit", "-m", "prepare: approve dependency")
        self.fix = self.git("rev-parse", "HEAD")
        record = provenance.record_inherited(
            self.path,
            self.fix,
            self.main,
            self.fp,
            "Maintainer",
            "dependency",
            "Dependency",
            self.fix,
            str(other),
            1,
            ["Contributor"],
            [],
            "Approved dependency used by this plan",
            [],
        )
        self.assertTrue(Path(record).is_file())
        self.commit_inherited(record, "record")
        self.git("switch", "-c", "session/inherited-review")
        attestation = self.inherited_attest(record)
        self.commit_inherited(attestation, "attest")
        self.assertIn(self.fix, provenance.check_subject_exceptions(self.path, "main"))

    def test_inherited_reapproval_requires_fresh_evidence(self):
        record = self.inherited_record()
        self.commit_inherited(record, "record")
        self.git("switch", "-c", "session/inherited-review")
        attestation = self.inherited_attest(record)
        self.commit_inherited(attestation, "attest")
        self.path.write_text(self.path.read_text().replace("Reviewer (Model)", "Other (Model)"))
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: replace approval")
        with self.assertRaisesRegex(ValueError, "stale main or approval"):
            provenance.check_subject_exceptions(self.path, "HEAD")
        renewed = self.inherited_record(supersede=[Path(record).stem])
        self.commit_inherited(renewed, "record")
        with self.assertRaisesRegex(ValueError, "verifier"):
            provenance.check_subject_exceptions(self.path, "HEAD")
        self.git("switch", "-c", "session/new-approval-review")
        again = self.inherited_attest(renewed, "refs/heads/session/new-approval-review")
        self.commit_inherited(again, "attest")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_inherited_competing_decisions_and_on_main_retirement(self):
        base = self.git("rev-parse", "HEAD")
        first = self.inherited_record()
        self.commit_inherited(first, "record")
        self.git("switch", "-c", "session/other-maintainer", base)
        second = self.inherited_record()
        self.commit_inherited(second, "record")
        self.git("merge", "--no-edit", "session/fix")
        with self.assertRaisesRegex(ValueError, "competing"):
            provenance.check_subject_exceptions(self.path, "HEAD")
        with self.assertRaisesRegex(ValueError, "supersede"):
            self.inherited_record(supersede=[Path(first).stem])
        merged = self.inherited_record(supersede=[Path(first).stem, Path(second).stem])
        self.commit_inherited(merged, "record")
        self.git("switch", "-c", "session/inherited-review")
        attestation = self.inherited_attest(merged)
        self.commit_inherited(attestation, "attest")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.git("switch", "main")
        self.git("merge", "--ff-only", "session/inherited-review")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), set())

    def test_inherited_duplicate_decision_origins_refuse(self):
        base = self.git("rev-parse", "HEAD")
        record = Path(self.inherited_record())
        payload = record.read_bytes()
        self.commit_inherited(str(record), "record")
        self.git("switch", "-c", "session/duplicate-origin", base)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_bytes(payload)
        self.git("config", "user.name", "Other Fixture")
        self.commit_inherited(str(record), "record")
        self.git("merge", "--no-edit", "session/fix")
        with self.assertRaisesRegex(ValueError, "ambiguous origins"):
            provenance.check_subject_exceptions(self.path, "HEAD")

    def disposition(self, replacement, reason="rejected", supersede=()):
        return provenance.record_disposition(
            self.path,
            self.fix,
            replacement,
            self.main,
            self.fp,
            "Maintainer",
            reason,
            "synthetic review: focused case failed",
            list(supersede),
        )

    def commit_disposition(self, path):
        self.git("add", "--", path)
        self.git("commit", "-m", "fixture review: record fix disposition")

    def replacement_attestation(self, replacement, record, session):
        return provenance.attest(
            self.path,
            replacement,
            Path(record).stem,
            "Reviewer",
            "Model",
            session,
        )

    def test_sibling_attestation_must_follow_disposition(self):
        replacement, record = self.replacement_fixture()
        self.git("switch", "-c", "session/early-review")
        attestation = self.replacement_attestation(
            replacement, record, "refs/heads/session/early-review"
        )
        self.commit_record(attestation)
        self.git("switch", "session/replacement-author")
        disposition = self.disposition(replacement)
        self.commit_disposition(disposition)
        self.git("merge", "--no-edit", "session/early-review")
        with self.assertRaisesRegex(ValueError, "post-disposition attestation"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_replacement_criterion_must_match_rejected_criterion(self):
        replacement, record = self.replacement_fixture("T1:2")
        with self.assertRaisesRegex(ValueError, "criterion does not match"):
            self.disposition(replacement)
        self.git("switch", "-c", "session/criterion-review")
        attestation = self.replacement_attestation(
            replacement, record, "refs/heads/session/criterion-review"
        )
        self.commit_record(attestation)
        self.git("switch", "session/replacement-author")
        # Simulate a committed producer bypass; the independent reader must reject it too.
        with patch.object(provenance, "disposition_relations"):
            forged = self.disposition(replacement)
        self.commit_disposition(forged)
        self.git("merge", "--no-edit", "session/criterion-review")
        with self.assertRaisesRegex(ValueError, "criterion does not match"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_divergent_dispositions_require_all_heads_and_fresh_attestation(self):
        replacement, record = self.replacement_fixture()
        base = self.git("rev-parse", "HEAD")
        first = self.disposition(replacement, "first review")
        self.commit_disposition(first)
        self.git("switch", "-c", "session/other-disposition", base)
        second = self.disposition(replacement, "second review")
        self.commit_disposition(second)
        self.git("merge", "--no-edit", "session/replacement-author")
        divergent = self.git("rev-parse", "HEAD")
        self.git("switch", "-c", "session/early-divergence-review", base)
        early = self.replacement_attestation(
            replacement, record, "refs/heads/session/early-divergence-review"
        )
        self.commit_record(early)
        self.git("switch", "-c", "session/divergence-check", divergent)
        self.git("merge", "--no-edit", "session/early-divergence-review")
        with self.assertRaisesRegex(ValueError, "one current head"):
            provenance.check_subject_exceptions(self.path, "main")
        self.git("switch", "session/other-disposition")
        with self.assertRaisesRegex(ValueError, "every current disposition head"):
            self.disposition(replacement, "renewed", [Path(first).stem])
        renewed = self.disposition(replacement, "renewed", [Path(first).stem, Path(second).stem])
        self.commit_disposition(renewed)
        self.git("switch", "-c", "session/renewal-review")
        attestation = self.replacement_attestation(
            replacement, record, "refs/heads/session/renewal-review"
        )
        self.commit_record(attestation)
        self.assertEqual(
            provenance.check_subject_exceptions(self.path, "main"), {self.fix, replacement}
        )

    def test_replacement_verifier_cannot_be_rejected_author(self):
        replacement, record = self.replacement_fixture()
        disposition = self.disposition(replacement)
        self.commit_disposition(disposition)
        self.git("switch", "session/fix")
        self.git("merge", "--ff-only", "session/replacement-author")
        with self.assertRaisesRegex(ValueError, "independent of rejected fix authors"):
            self.replacement_attestation(replacement, record, "refs/heads/session/fix")
        base = self.git("rev-parse", "HEAD")
        with patch.object(provenance, "linked_dispositions", return_value=[]):
            forged = self.replacement_attestation(replacement, record, "refs/heads/session/fix")
        self.commit_record(forged)
        with self.assertRaisesRegex(ValueError, "verifier is not independent"):
            provenance.check_subject_exceptions(self.path, "main")
        self.git("switch", "-c", "session/independent-review", base)
        attestation = self.replacement_attestation(
            replacement, record, "refs/heads/session/independent-review"
        )
        self.commit_record(attestation)
        self.assertEqual(
            provenance.check_subject_exceptions(self.path, "main"), {self.fix, replacement}
        )

    def test_merged_prerequisite_conflicts_with_standalone_evidence(self):
        approval = f"| now | E2 | Maintainer | Approved {self.fix} for focused verification |"
        content = self.path.read_text().replace(
            "## Plan review history", approval + "\n## Plan review history"
        )
        self.path.write_text(content)
        line = content.splitlines().index(approval) + 1
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: approve verification prerequisite")
        base = self.git("rev-parse", "HEAD")
        record = self.authorize()
        self.commit_record(record)
        attestation = self.attest(record)
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        with self.assertRaisesRegex(ValueError, "conflicts with standalone fix evidence"):
            provenance.record_prerequisite(
                self.path,
                self.fix,
                self.main,
                self.fp,
                "Maintainer",
                "refs/heads/session/fix",
                "E2",
                base,
                line,
                "unblock",
                [],
            )
        self.git("switch", "-c", "session/prerequisite-author", base)
        prerequisite = provenance.record_prerequisite(
            self.path,
            self.fix,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/fix",
            "E2",
            base,
            line,
            "unblock",
            [],
        )
        self.git("add", "--", prerequisite)
        self.git("commit", "-m", "fixture review: record verification prerequisite")
        self.git("switch", "-c", "session/prerequisite-review")
        verified = provenance.attest_prerequisite(
            self.path,
            self.fix,
            Path(prerequisite).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/prerequisite-review",
            ["bun run focused"],
            "passed",
        )
        self.git("add", "--", verified)
        self.git("commit", "-m", "fixture review: attest verification prerequisite")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.git("merge", "--no-edit", "session/auditor")
        with self.assertRaisesRegex(ValueError, "conflicts with standalone fix evidence"):
            provenance.check_subject_exceptions(self.path, "main")

    def subject_record(self, scope=("T1:1=example.txt",), supersede=(), **pins):
        return provenance.record_subject_exception(
            self.path,
            pins.get("fix", self.fix),
            pins.get("main", self.git("rev-parse", "refs/heads/main")),
            pins.get("fingerprint", self.fp),
            "Maintainer",
            scope,
            ["Fixture contributor"],
            ["refs/heads/session/fix"],
            "Complete change falls within the recorded criterion",
            supersede,
        )

    def subject_attest(self, record, checked_head=None):
        return provenance.attest_subject_exception(
            self.path,
            self.fix,
            Path(record).stem,
            checked_head or self.git("rev-parse", "HEAD"),
            "Independent Reviewer",
            "Fixture Model",
            self.git("symbolic-ref", "HEAD"),
            "Separate contributor and verifier histories",
            "Reviewed every hunk against the mapped criterion",
            ["bun run focused"],
            "passed",
        )

    def commit_subject_evidence(self, path, action):
        self.git("add", "--", str(path))
        self.git(
            "--no-replace-objects", "commit", "-m", f"fixture review: {action} subject exception"
        )

    def test_subject_exception_writes_only_evidence_and_checks_original_git(self):
        prior_env = os.environ.get("GIT_NO_REPLACE_OBJECTS")
        parent = self.git("rev-parse", f"{self.fix}^")
        tree = self.git("rev-parse", f"{self.fix}^{{tree}}")
        fake = self.git("commit-tree", f"{parent}^{{tree}}", "-p", parent, "-m", "fixture T1: fake")
        self.git("replace", self.fix, fake)
        self.assertIn("Invalid commit subject: fix: example", close_plan.commit_errors(self.path))

        record = self.subject_record()
        self.assertEqual(
            self.git("--no-replace-objects", "status", "--short", "--untracked-files=all"),
            f"?? {record}",
        )
        self.assertEqual(self.git("rev-parse", "HEAD"), self.fix)
        value = json.loads(Path(record).read_bytes())
        self.assertEqual((value["parent_oid"], value["tree_oid"]), (parent, tree))
        self.commit_subject_evidence(record, "record")
        with self.assertRaisesRegex(ValueError, "verifier must"):
            provenance.check_subject_exceptions(self.path, "HEAD")
        with self.assertRaisesRegex(ValueError, "not independent"):
            self.subject_attest(record)

        self.git("--no-replace-objects", "switch", "-c", "session/independent")
        checked = self.git("rev-parse", "HEAD")
        self.git("commit", "--allow-empty", "-m", "fixture review: other observation")
        with self.assertRaisesRegex(ValueError, "checked HEAD.*moved"):
            self.subject_attest(record, checked)
        self.assertEqual(self.git("status", "--short"), "")
        attestation = self.subject_attest(record)
        self.assertEqual(
            self.git("status", "--short", "--untracked-files=all"), f"?? {attestation}"
        )
        self.commit_subject_evidence(attestation, "attest")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.assertEqual(close_plan.commit_errors(self.path), [])
        self.assertEqual(os.environ.get("GIT_NO_REPLACE_OBJECTS"), prior_env)

    def test_subject_exception_scope_maps_exact_paths_and_criteria(self):
        mode = Path("mode.txt")
        mode.write_text("mode only\n")
        self.git("add", "--", str(mode))
        self.git("commit", "-m", "fixture review: seed mode")
        self.git("mv", "example.txt", "renamed=example.txt")
        mode.chmod(0o755)
        self.git("add", "--", str(mode))
        self.git("commit", "-m", "docs: rename and mode")
        self.fix = self.git("rev-parse", "HEAD")
        map_entries = (
            "T1:1=example.txt",
            "T1:1=renamed=example.txt",
            "T1:2=renamed=example.txt",
            "T1:1=mode.txt",
        )
        for scope, reason in (
            (map_entries[1:], "exact changed path set"),
            ((*map_entries, "T1:1=extra.txt"), "exact changed path set"),
            ((*map_entries, map_entries[0]), "Duplicate scope entry"),
            ((*map_entries, "T1:9=mode.txt"), "criterion not found"),
        ):
            with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, reason):
                self.subject_record(scope)
        record = self.subject_record(map_entries)
        self.assertEqual(
            {
                key: list(value)
                for key, value in json.loads(Path(record).read_bytes())["scope"].items()
            },
            {
                "example.txt": ["T1:1"],
                "mode.txt": ["T1:1"],
                "renamed=example.txt": ["T1:1", "T1:2"],
            },
        )
        self.commit_subject_evidence(record, "record")
        self.git("switch", "-c", "session/independent")
        self.commit_subject_evidence(self.subject_attest(record), "attest")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_subject_exception_competing_heads_renew_and_retire(self):
        first = self.subject_record()
        self.commit_subject_evidence(first, "record")
        self.git("switch", "-c", "session/other-maintainer", self.fix)
        second = self.subject_record()
        self.commit_subject_evidence(second, "record")
        self.git("merge", "--no-edit", "session/fix")
        with self.assertRaisesRegex(ValueError, "Competing subject exception"):
            provenance.check_subject_exceptions(self.path, "main")
        with self.assertRaisesRegex(ValueError, "supersede"):
            self.subject_record(supersede=[Path(first).stem])
        previous = {item: Path(item).read_bytes() for item in (first, second)}
        renewed = self.subject_record(supersede=[Path(first).stem, Path(second).stem])
        self.commit_subject_evidence(renewed, "record")
        self.git("switch", "-c", "session/independent")
        checked = self.subject_attest(renewed)
        self.commit_subject_evidence(checked, "attest")
        self.path.write_text(
            self.path.read_text().replace(
                "- **Progress:** [x] Complete", "- **Progress:** [x] Completed with observations"
            )
        )
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: update neutral progress")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

        main = self.git(
            "commit-tree", f"{self.main}^{{tree}}", "-p", self.main, "-m", "advance main"
        )
        self.git("branch", "-f", "main", main)
        with self.assertRaisesRegex(ValueError, "Stale subject exception main"):
            provenance.check_subject_exceptions(self.path, "HEAD")
        record = self.subject_record(supersede=[Path(renewed).stem])
        self.commit_subject_evidence(record, "record")
        self.git("switch", "-c", "session/renewal-review")
        self.commit_subject_evidence(self.subject_attest(record), "attest")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.assertEqual({item: Path(item).read_bytes() for item in previous}, previous)
        self.git("branch", "-f", "main", self.fix)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "HEAD"), set())

    def test_subject_exception_role_conflict_after_merge(self):
        subject = self.subject_record()
        self.commit_subject_evidence(subject, "record")
        self.git("switch", "-c", "session/independent")
        self.commit_subject_evidence(self.subject_attest(subject), "attest")
        self.assertEqual(close_plan.commit_errors(self.path), [])

        self.git("switch", "-c", "session/standalone", self.fix)
        legacy = self.authorize()
        self.commit_record(legacy)
        self.commit_record(self.attest(legacy))
        self.assertEqual(close_plan.commit_errors(self.path), [])
        with self.assertRaisesRegex(ValueError, "Conflicting provenance role"):
            self.subject_record()
        self.git("merge", "--no-edit", "session/independent")
        with self.assertRaisesRegex(ValueError, f"Subject exception {self.fix}: Conflicting"):
            provenance.check_subject_exceptions(self.path, "HEAD")
        self.git("branch", "-f", "main", self.fix)
        with self.assertRaisesRegex(ValueError, "Conflicting provenance role"):
            provenance.check_subject_exceptions(self.path, "HEAD")

    def test_subject_exception_requires_literal_branch_refs(self):
        record = self.subject_record()
        self.commit_subject_evidence(record, "record")
        self.git("switch", "-c", "session/independent")
        self.git("tag", "refs/heads/main", self.main)
        self.git("branch", "-D", "main")
        self.assertEqual(self.git("rev-parse", "--verify", "refs/heads/main"), self.main)
        with self.assertRaisesRegex(ValueError, "refs/heads/main"):
            self.subject_record()
        with self.assertRaisesRegex(ValueError, "refs/heads/main"):
            self.subject_attest(record)
        self.assertTrue(
            any("refs/heads/main" in error for error in close_plan.closure_errors(self.path))
        )

        self.git("tag", "-d", "refs/heads/main")
        self.git("branch", "main", self.main)
        plan_tip = self.git("rev-parse", "refs/heads/plan/fixture")
        self.git("tag", "refs/heads/plan/fixture", plan_tip)
        self.git("branch", "-D", "plan/fixture")
        self.assertEqual(self.git("rev-parse", "--verify", "refs/heads/plan/fixture"), plan_tip)
        with self.assertRaisesRegex(ValueError, "Session is not based on owning plan branch"):
            self.subject_record()
        with self.assertRaisesRegex(ValueError, "Session is not based on owning plan branch"):
            self.subject_attest(record)
        self.assertIn("Wrong plan branch", close_plan.closure_errors(self.path))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_subject_exception_rejects_copied_historical_origins(self):
        for action in ("record", "attest"):
            with self.subTest(action=action):
                self.git("switch", "-c", f"session/original-{action}", self.fix)
                evidence = self.subject_record()
                self.commit_subject_evidence(evidence, "record")
                if action == "attest":
                    self.git("switch", "-c", "session/independent")
                    self.commit_subject_evidence(self.subject_attest(evidence), "attest")
                origin = self.git("rev-parse", "HEAD")
                copy = self.git(
                    "-c",
                    "user.name=Sibling Committer",
                    "commit-tree",
                    f"{origin}^{{tree}}",
                    "-p",
                    self.git("rev-parse", f"{origin}^"),
                    "-m",
                    f"fixture review: {action} subject exception",
                )
                self.assertNotEqual(copy, origin)
                self.git("merge", "--no-edit", copy)
                with self.assertRaisesRegex(ValueError, "evidence must have a unique origin"):
                    provenance.check_subject_exceptions(self.path, "main")
                self.git("branch", "-f", "main", self.fix)
                self.assertTrue(
                    any(
                        "evidence must have a unique origin" in error
                        for error in close_plan.commit_errors(self.path, base="HEAD")
                    )
                )
                self.git("branch", "-f", "main", self.main)

    def test_subject_exception_forged_pins_and_origin_refuse(self):
        with self.assertRaisesRegex(ValueError, "Expected full"):
            self.subject_record(fix=self.fix[:8])
        with self.assertRaisesRegex(ValueError, "Expected plan fingerprint"):
            self.subject_record(fingerprint="sha256:" + "0" * 64)
        self.git("switch", "-c", "session/ineligible")
        request = Path("specification/requests/request.md")
        request.parent.mkdir()
        request.write_text("request gate data\n")
        self.git("add", "--", str(request))
        self.git("commit", "-m", "docs: change request evidence")
        with self.assertRaisesRegex(ValueError, "excluded workflow path"):
            self.subject_record(fix=self.git("rev-parse", "HEAD"))
        self.git("switch", "session/fix")
        record = Path(self.subject_record())
        raw = record.read_bytes()
        record.unlink()
        for field, value, reason in (
            ("tree_oid", self.git("rev-parse", f"{self.main}^{{tree}}"), "parent or tree mismatch"),
            ("slug", "another-plan", "mismatched subject-exception"),
        ):
            with self.subTest(field=field):
                self.git("switch", "-c", f"session/forged-{field}", self.fix)
                forged = json.loads(raw)
                forged[field] = value
                data = provenance.canonical(forged)
                path = record.with_name(provenance.sha(data) + ".subject-exception")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data + b"\n")
                self.commit_subject_evidence(path, "record")
                with self.assertRaisesRegex(ValueError, reason):
                    provenance.check_subject_exceptions(self.path, "main")

        self.git("switch", "-c", "session/uncorrupted", self.fix)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_bytes(raw)
        self.commit_subject_evidence(record, "record")
        self.git("switch", "-c", "session/independent")
        attestation = self.subject_attest(record)
        self.git("commit", "--allow-empty", "-m", "fixture review: moved before commit")
        self.commit_subject_evidence(attestation, "attest")
        with self.assertRaisesRegex(ValueError, "Stale subject exception attestation origin"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_exact_fix_requires_committed_independent_attestation(self):
        self.assertIn("Invalid commit subject", "\n".join(close_plan.commit_errors(self.path)))
        path = self.authorize()
        raw = Path(path).read_bytes()
        self.assertEqual(raw, provenance.canonical(json.loads(raw)) + b"\n")
        self.commit_record(path)
        with self.assertRaisesRegex(ValueError, "attestation"):
            provenance.check_subject_exceptions(self.path, "main")
        attestation = self.attest(path)
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.assertEqual(close_plan.commit_errors(self.path), [])
        Path("extra.txt").write_text("extra")
        self.git("add", "--", "extra.txt")
        self.git("commit", "-m", "fix: unrelated")
        self.assertIn("Invalid commit subject: fix: unrelated", close_plan.commit_errors(self.path))

    def test_two_rejections_need_later_independent_replacement_attestation(self):
        first = self.authorize()
        first_bytes = Path(first).read_bytes()
        self.commit_record(first)
        Path("second.txt").write_text("failed again\n")
        self.git("add", "--", "second.txt")
        self.git("commit", "-m", "fix: second rejected attempt")
        second = self.git("rev-parse", "HEAD")
        second_record = provenance.authorise(
            self.path,
            second,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/fix",
            "second attempt",
            "T1:1",
            [],
        )
        self.commit_record(second_record)
        Path("replacement.txt").write_text("corrected\n")
        self.git("add", "--", "replacement.txt")
        self.git("commit", "-m", "fix: replacement")
        replacement = self.git("rev-parse", "HEAD")
        replacement_record = provenance.authorise(
            self.path,
            replacement,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/fix",
            "replacement",
            "T1:1",
            [],
        )
        self.commit_record(replacement_record)
        with self.assertRaises(ValueError):
            provenance.check_subject_exceptions(self.path, "main")
        with self.assertRaisesRegex(ValueError, "distinct later"):
            provenance.record_disposition(
                self.path,
                self.fix,
                self.fix,
                self.main,
                self.fp,
                "Maintainer",
                "rejected",
                "review failed",
                [],
            )
        for rejected in (self.fix, second):
            disposition = provenance.record_disposition(
                self.path,
                rejected,
                replacement,
                self.main,
                self.fp,
                "Maintainer",
                "rejected",
                "review notes: focused case failed",
                [],
            )
            self.git("add", "--", disposition)
            self.git("commit", "-m", "fixture review: record fix disposition")
        with self.assertRaisesRegex(ValueError, "attestation"):
            provenance.check_subject_exceptions(self.path, "main")
        with self.assertRaisesRegex(ValueError, "different session"):
            provenance.attest(
                self.path,
                replacement,
                Path(replacement_record).stem,
                "Reviewer",
                "Model",
                "refs/heads/session/fix",
            )
        self.git("switch", "-c", "session/replacement-review")
        attestation = provenance.attest(
            self.path,
            replacement,
            Path(replacement_record).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/replacement-review",
        )
        self.commit_record(attestation)
        self.assertEqual(
            provenance.check_subject_exceptions(self.path, "main"), {self.fix, second, replacement}
        )
        self.assertEqual(close_plan.commit_errors(self.path), [])
        self.assertEqual(Path(first).read_bytes(), first_bytes)
        renewed = self.authorize([Path(first).stem])
        self.commit_record(renewed)
        with self.assertRaisesRegex(ValueError, "graph has changed"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_prerequisite_requires_exact_approval_and_independent_attestation(self):
        approval_line = f"| now | E2 | Maintainer | Approved verification prerequisite {self.fix[:8]} for the focused check |"
        content = self.path.read_text().replace(
            "## Plan review history", approval_line + "\n## Plan review history"
        )
        self.path.write_text(content)
        line = content.splitlines().index(approval_line) + 1
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: approve verification prerequisite")
        approval_commit = self.git("rev-parse", "HEAD")
        args = (
            self.path,
            self.fix,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/fix",
            "E2",
            approval_commit,
            line,
            "unblock verification",
            [],
        )
        with self.assertRaisesRegex(ValueError, "escalation"):
            provenance.record_prerequisite(*args[:6], "E3", *args[7:])
        with self.assertRaisesRegex(ValueError, "outside"):
            provenance.record_prerequisite(*args[:8], 9999, *args[9:])
        record = provenance.record_prerequisite(*args)
        self.git("add", "--", record)
        self.git("commit", "-m", "fixture review: record verification prerequisite")
        with self.assertRaisesRegex(ValueError, "attestation"):
            provenance.check_subject_exceptions(self.path, "main")
        with self.assertRaisesRegex(ValueError, "different session"):
            provenance.attest_prerequisite(
                self.path,
                self.fix,
                Path(record).stem,
                "Reviewer",
                "Model",
                "refs/heads/session/fix",
                ["bun run focused"],
                "passed",
            )
        self.git("switch", "-c", "session/prerequisite-review")
        with self.assertRaisesRegex(ValueError, "sole approval"):
            provenance.attest_prerequisite(
                self.path,
                self.fix,
                "0" * 64,
                "Reviewer",
                "Model",
                "refs/heads/session/prerequisite-review",
                ["bun run focused"],
                "passed",
            )
        attestation = provenance.attest_prerequisite(
            self.path,
            self.fix,
            Path(record).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/prerequisite-review",
            ["bun run focused"],
            "passed",
        )
        self.git("add", "--", attestation)
        self.git("commit", "-m", "fixture review: attest verification prerequisite")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.assertEqual(close_plan.commit_errors(self.path), [])
        renewed = provenance.record_prerequisite(*args[:-1], [Path(record).stem])
        self.git("add", "--", renewed)
        self.git("commit", "-m", "fixture review: record verification prerequisite")
        with self.assertRaisesRegex(ValueError, "attestation"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_prerequisite_resolves_committed_sidecar_history(self):
        plan_records.history_split(Path.cwd(), self.path, "split history")
        sidecar = self.path.parent / "history" / self.path.name
        approval = f"| now | E3 | Maintainer | Approved {self.fix} for focused verification |"
        content = sidecar.read_text().replace(
            "## Plan review history", approval + "\n## Plan review history"
        )
        sidecar.write_text(content)
        line = content.splitlines().index(approval) + 1
        self.git("add", "--", str(self.path), str(sidecar))
        self.git("commit", "-m", "fixture review: approve verification prerequisite")
        commit = self.git("rev-parse", "HEAD")
        record = provenance.record_prerequisite(
            self.path,
            self.fix,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/fix",
            "E3",
            commit,
            line,
            "unblock",
            [],
        )
        value = json.loads(Path(record).read_bytes())
        self.assertEqual(value["approval_path"], str(sidecar))
        self.assertEqual(value["approval_blob"], self.git("rev-parse", f"{commit}:{sidecar}"))
        self.assertEqual(value["approval_text"], approval)
        self.git("add", "--", record)
        self.git("commit", "-m", "fixture review: record verification prerequisite")
        self.git("switch", "-c", "session/sidecar-review")
        attestation = provenance.attest_prerequisite(
            self.path,
            self.fix,
            Path(record).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/sidecar-review",
            ["bun run focused"],
            "passed",
        )
        self.git("add", "--", attestation)
        self.git("commit", "-m", "fixture review: attest verification prerequisite")
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_five_commit_cli_closure_and_refusals(self):
        self.git("switch", "-c", "session/five-author", f"{self.fix}^")
        script = WORKFLOW_ROOT / "global-skills/verify-implementation/scripts/close_plan.py"
        Path("package.json").write_text(
            json.dumps({"scripts": {"plans:close": f'python3 "{script}"'}}) + "\n"
        )
        self.git("add", "--", "package.json")
        self.git("commit", "-m", "fixture review: install closure wrapper")

        def cli(command, *args, succeeds=True):
            result = subprocess.run(
                ["bun", "run", "plans:close", command, str(self.path), *args],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode == 0, succeeds, result.stdout + result.stderr)
            return result.stdout.strip()

        def evidence(command, subject, *args):
            path = cli(command, *args).split(": ", 1)[1]
            self.git("add", "--", path)
            self.git("commit", "-m", f"fixture review: {subject}")
            return path

        def refuse():
            cli("commits", succeeds=False)
            cli("check", succeeds=False)
            cli(
                "close",
                "--agent",
                "Reviewer",
                "--model",
                "Model",
                "--summary",
                "blocked",
                succeeds=False,
            )
            self.assertFalse(Path("specification/plans/archive/fixture.md").exists())
            self.assertTrue(self.path.is_file())

        common = [
            "--expect-main",
            self.main,
            "--expect-plan-hash",
            self.fp,
            "--maintainer",
            "Maintainer",
        ]
        prerequisites = []
        for n in (2, 3):
            target = Path(f"prerequisite-{n}.txt")
            target.write_text(f"verification blocker {n}\n")
            self.git("add", "--", str(target))
            self.git("commit", "-m", f"fix: verification prerequisite {n}")
            fix = self.git("rev-parse", "HEAD")
            line_text = (
                f"| now | E{n} | Maintainer | Approved {fix[:8]} for focused verification {n} |"
            )
            content = self.path.read_text().replace(
                "## Plan review history", line_text + "\n## Plan review history"
            )
            self.path.write_text(content)
            line = content.splitlines().index(line_text) + 1
            self.git("add", "--", str(self.path))
            self.git("commit", "-m", f"fixture review: approve prerequisite {n}")
            prerequisites.append((fix, self.git("rev-parse", "HEAD"), str(line), f"E{n}"))
        Path("example.txt").write_text("failed case one\n")
        self.git("add", "--", "example.txt")
        self.git("commit", "-m", "fix: first rejected attempt")
        self.fix = self.git("rev-parse", "HEAD")
        first_record = evidence(
            "authorize-fix",
            "record authorised fix",
            "--commit",
            self.fix,
            *common,
            "--fix-session",
            "refs/heads/session/five-author",
            "--reason",
            "first rejected attempt",
            "--criterion",
            "T1:1",
        )
        original_bytes = Path(first_record).read_bytes()
        Path("second-rejected.txt").write_text("failed case two\n")
        self.git("add", "--", "second-rejected.txt")
        self.git("commit", "-m", "fix: second rejected attempt")
        second = self.git("rev-parse", "HEAD")
        second_record = evidence(
            "authorize-fix",
            "record authorised fix",
            "--commit",
            second,
            *common,
            "--fix-session",
            "refs/heads/session/five-author",
            "--reason",
            "second rejected attempt",
            "--criterion",
            "T1:1",
        )
        second_bytes = Path(second_record).read_bytes()
        Path("replacement.txt").write_text("both failed cases corrected\n")
        self.git("add", "--", "replacement.txt")
        self.git("commit", "-m", "fix: final replacement")
        replacement = self.git("rev-parse", "HEAD")
        replacement_record = evidence(
            "authorize-fix",
            "record authorised fix",
            "--commit",
            replacement,
            *common,
            "--fix-session",
            "refs/heads/session/five-author",
            "--reason",
            "correct both failures",
            "--criterion",
            "T1:1",
        )
        self.assertEqual(
            len({self.fix, second, replacement, prerequisites[0][0], prerequisites[1][0]}), 5
        )
        self.assertTrue(
            all(
                provenance.ancestor(earlier, later)
                for earlier, later in zip(
                    [prerequisites[0][0], prerequisites[1][0], self.fix, second],
                    [prerequisites[1][0], self.fix, second, replacement],
                )
            )
        )
        print(
            f"FIVE-COMMIT FIXTURE: rejected={self.fix},{second}; replacement={replacement}; prerequisites={prerequisites[0][0]},{prerequisites[1][0]}"
        )
        refuse()
        dispositions = []
        for rejected, note in (
            (self.fix, "synthetic review one: case A failed"),
            (second, "synthetic review two: case B failed"),
        ):
            dispositions.append(
                evidence(
                    "record-fix-disposition",
                    "record fix disposition",
                    "--commit",
                    rejected,
                    "--replacement",
                    replacement,
                    *common,
                    "--reason",
                    "rejected after review",
                    "--failed-review",
                    note,
                )
            )
            refuse()
        approvals = []
        cli(
            "record-verification-prerequisite",
            "--commit",
            prerequisites[1][0],
            *common,
            "--prerequisite-session",
            "refs/heads/session/five-author",
            "--escalation",
            prerequisites[0][3],
            "--approval-commit",
            prerequisites[0][1],
            "--approval-line",
            prerequisites[0][2],
            "--reason",
            "swapped approval",
            succeeds=False,
        )
        for fix, commit, line, escalation in prerequisites:
            approvals.append(
                evidence(
                    "record-verification-prerequisite",
                    "record verification prerequisite",
                    "--commit",
                    fix,
                    *common,
                    "--prerequisite-session",
                    "refs/heads/session/five-author",
                    "--escalation",
                    escalation,
                    "--approval-commit",
                    commit,
                    "--approval-line",
                    line,
                    "--reason",
                    "separately approved",
                )
            )
            refuse()
        self.git("switch", "-c", "session/five-verifier")
        replacement_attestation = evidence(
            "attest-fix",
            "attest authorised fix",
            "--commit",
            replacement,
            "--authorisation",
            Path(replacement_record).stem,
            "--agent",
            "Reviewer",
            "--model",
            "Model",
            "--session",
            "refs/heads/session/five-verifier",
        )
        refuse()
        prerequisite_attestations = []
        for index, ((fix, _, _, _), approval) in enumerate(zip(prerequisites, approvals)):
            prerequisite_attestations.append(
                evidence(
                    "attest-verification-prerequisite",
                    "attest verification prerequisite",
                    "--commit",
                    fix,
                    "--approval",
                    Path(approval).stem,
                    "--agent",
                    "Reviewer",
                    "--model",
                    "Model",
                    "--session",
                    "refs/heads/session/five-verifier",
                    "--command",
                    "bun run focused",
                    "--evidence",
                    "PASS focused verification",
                )
            )
            if index == 0:
                refuse()
        self.assertEqual(cli("commits"), "PASS")
        self.assertEqual(cli("check"), "PASS")
        tip = self.git("rev-parse", "HEAD")
        self.assertEqual(Path(first_record).read_bytes(), original_bytes)
        self.assertEqual(Path(second_record).read_bytes(), second_bytes)
        for path, phrase in zip(dispositions, ("case A failed", "case B failed")):
            self.assertIn(phrase, json.loads(Path(path).read_bytes())["failed_review"])

        for index, missing in enumerate(
            dispositions + approvals + [replacement_attestation] + prerequisite_attestations
        ):
            self.git("switch", "-c", f"session/five-missing-{index}", tip)
            self.git("rm", "--", missing)
            self.git("commit", "-m", "fixture review: remove evidence")
            result = subprocess.run(
                [
                    "bun",
                    "run",
                    "plans:close",
                    "close",
                    str(self.path),
                    "--agent",
                    "Reviewer",
                    "--model",
                    "Model",
                    "--summary",
                    "blocked",
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(missing, result.stderr)
            self.assertIn("Missing committed evidence", result.stderr)
            self.assertFalse(Path("specification/plans/archive/fixture.md").exists())
            self.git("switch", "session/five-verifier")

        self.git("switch", "-c", "session/five-unrelated")
        Path("unrelated.txt").write_text("unapproved\n")
        self.git("add", "--", "unrelated.txt")
        self.git("commit", "-m", "fix: unrelated")
        refuse()
        self.git("switch", "session/five-verifier")
        self.git("switch", "-c", "session/five-cherry", tip)
        self.git("rm", "--", "example.txt")
        self.git("commit", "-m", "fixture review: prepare cherry-pick")
        self.git("cherry-pick", self.fix)
        self.assertNotEqual(self.git("rev-parse", "HEAD"), self.fix)
        refuse()
        self.git("switch", "session/five-verifier")
        self.git("switch", "-c", "session/five-other-blocker", tip)
        self.path.write_text(
            self.path.read_text().replace(
                "## Risks and open questions",
                "- [ ] Outstanding definition of done\n## Risks and open questions",
            )
        )
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: retain outstanding check")
        output = subprocess.run(
            [
                "bun",
                "run",
                "plans:close",
                "close",
                str(self.path),
                "--agent",
                "Reviewer",
                "--model",
                "Model",
                "--summary",
                "blocked",
            ],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(output.returncode, 0)
        self.assertIn("Unchecked item in Verification and definition of done", output.stderr)
        self.assertFalse(Path("specification/plans/archive/fixture.md").exists())
        self.git("switch", "session/five-verifier")
        self.git("branch", "-f", "main", "plan/fixture")
        refuse()
        self.git("branch", "-f", "main", self.main)
        self.git("switch", "-c", "session/five-fingerprint", tip)
        changed = review.substitute_metadata(
            self.path.read_text(),
            status="draft",
            reviewer="—",
            verified="—",
            decision="pending",
            digest="—",
        ).replace("- [x] Done", "- [x] Done under revised approval")
        self.path.write_text(changed)
        index = Path("specification/plans/README.md")
        index.write_text(index.read_text().replace("| implemented |", "| draft |"))
        review.record(self.path, "submit", "Author", "Model", "")
        review.record(self.path, "approve", "Reviewer2", "Model", "revised")
        with patch(
            "sys.argv",
            [
                "task_gate",
                str(self.path),
                "--mark-implemented",
                "--agent",
                "Builder",
                "--model",
                "Model",
            ],
        ):
            self.assertEqual(task_gate.main(), 0)
        self.git("add", "--", str(self.path), str(index))
        self.git("commit", "-m", "fixture review: reapprove criterion")
        refuse()
        self.git("switch", "session/five-verifier")
        cli("close", "--agent", "Reviewer", "--model", "Model", "--summary", "five roles verified")
        self.assertTrue(Path("specification/plans/archive/fixture.md").is_file())
        self.assertEqual(Path(first_record).read_bytes(), original_bytes)
        self.assertEqual(Path(second_record).read_bytes(), second_bytes)
        for path, phrase in zip(dispositions, ("case A failed", "case B failed")):
            self.assertIn(phrase, json.loads(Path(path).read_bytes())["failed_review"])

    def test_authorise_and_attest_with_committed_history_sidecar(self):
        plan_records.history_split(Path.cwd(), self.path, "test history split")
        sidecar = self.path.parent / "history" / self.path.name
        self.git("add", "--", str(self.path), str(sidecar))
        self.git("commit", "-m", "fixture review: split history")

        committed_history = sidecar.read_text()
        sidecar.write_text(committed_history.replace("Reviewer (Model)", "Uncommitted (Model)"))
        with self.assertRaisesRegex(ValueError, "No matching approved independent-review record"):
            review.check(review.read(self.path), require_ready=True)
        _, blob, fingerprint = provenance.plan_at("HEAD", self.path)
        self.assertEqual(blob, self.git("rev-parse", f"HEAD:{self.path}"))
        self.assertEqual(fingerprint, self.fp)
        sidecar.write_text(committed_history)

        record = self.authorize()
        self.assertEqual(json.loads(Path(record).read_bytes())["plan_blob_oid"], blob)
        self.commit_record(record)
        self.commit_record(self.attest(record))
        self.assertEqual(close_plan.commit_errors(self.path), [])

    def test_strict_json_and_criterion(self):
        self.assertEqual(
            provenance.criterion(self.path.read_text(), "T1:1"),
            hashlib.sha256(b"  - [ ] Done").hexdigest(),
        )
        for locator in ("T1:0", "T1:2", "T01:1", "R1:1"):
            with self.subTest(locator=locator), self.assertRaises(ValueError):
                provenance.criterion(self.path.read_text(), locator)
        path = self.authorize()
        raw = Path(path).read_bytes()
        value = json.loads(raw)
        self.assertEqual(hashlib.sha256(provenance.canonical(value)).hexdigest(), Path(path).stem)
        for bad in (json.dumps(value).encode() + b"\n", raw + b"\n", b'{"schema":1,"schema":1}\n'):
            with self.subTest(bad=bad[:30]), self.assertRaises(ValueError):
                provenance.parse(bad, "record")

    def test_authorisation_validates_before_writing(self):
        invalid = [
            (self.fix[:8], self.main, self.fp, "T1:1"),
            (self.fix, "0" * len(self.main), self.fp, "T1:1"),
            (self.fix, self.main, "sha256:" + "0" * 64, "T1:1"),
            (self.fix, self.main, self.fp, "T1:2"),
        ]
        for fix, main, fp, locator in invalid:
            with self.subTest(locator=locator, fix=fix), self.assertRaises(ValueError):
                provenance.authorise(
                    self.path,
                    fix,
                    main,
                    fp,
                    "Maintainer",
                    "refs/heads/session/fix",
                    "reason",
                    locator,
                    [],
                )
        self.assertFalse(Path("specification/plans/fix-authorisations").exists())

    def test_authorisation_rejects_dirty_tracked_inputs_and_uncommitted_evidence(self):
        Path("example.txt").write_text("uncommitted\n")
        with self.assertRaisesRegex(ValueError, "Tracked worktree must be clean"):
            self.authorize()
        self.assertFalse(Path("specification/plans/fix-authorisations").exists())
        Path("example.txt").write_text("fixed\n")
        path = self.authorize()
        before = Path(path).read_bytes()
        with self.assertRaisesRegex(ValueError, "must be committed"):
            self.authorize()
        self.assertEqual(Path(path).read_bytes(), before)

    def test_attestation_rejects_fix_session_and_unknown_generation(self):
        path = self.authorize()
        self.commit_record(path)
        with self.assertRaisesRegex(ValueError, "different session"):
            provenance.attest(
                self.path, self.fix, Path(path).stem, "Reviewer", "Model", "refs/heads/session/fix"
            )
        self.assertFalse(Path(path).with_suffix(".attestation").exists())
        self.git("switch", "-c", "session/independent-review")
        with self.assertRaisesRegex(ValueError, "sole current head"):
            provenance.attest(
                self.path,
                self.fix,
                "0" * 64,
                "Reviewer",
                "Model",
                "refs/heads/session/independent-review",
            )
        self.assertFalse(Path(path).with_suffix(".attestation").exists())

    def test_evidence_origin_cannot_include_an_unrelated_file(self):
        path = self.authorize()
        Path("extra-evidence.txt").write_text("unrelated\n")
        self.git("add", "--", path, "extra-evidence.txt")
        self.git("commit", "-m", "fixture review: record authorised fix")
        with self.assertRaisesRegex(ValueError, "commit only"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_committed_record_rejects_wrong_exact_objects_and_criterion(self):
        provisional = self.authorize()
        original = json.loads(Path(provisional).read_bytes())
        Path(provisional).unlink()
        bad_values = (
            ("parent_oid", self.main),
            ("tree_oid", self.main),
            ("main_oid", "0" * len(self.main)),
            ("plan_blob_oid", self.fix),
            ("plan_fingerprint", "sha256:" + "0" * 64),
            ("criterion_sha256", "0" * 64),
            ("slug", "different-plan"),
        )
        for number, (field, value) in enumerate(bad_values):
            with self.subTest(field=field):
                self.git("switch", "-c", f"session/tamper-{number}", self.fix)
                altered = {**original, field: value}
                payload = provenance.canonical(altered)
                path = Path(provenance.fix_directory("fixture", self.fix)) / (
                    provenance.sha(payload) + ".record"
                )
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload + b"\n")
                self.commit_record(str(path))
                with self.assertRaises(ValueError):
                    provenance.check_subject_exceptions(self.path, "main")

    def test_successor_rejects_forged_or_incomplete_historical_origins(self):
        first = self.authorize()
        self.commit_record(first)
        before_successor = self.git("rev-parse", "HEAD")
        successor = self.authorize([Path(first).stem])
        original = json.loads(Path(successor).read_bytes())
        Path(successor).unlink()
        for name in ("missing", "extra", "unknown", "duplicate"):
            with self.subTest(case=name):
                self.git("switch", "-c", f"session/origin-{name}", before_successor)
                changed = json.loads(json.dumps(original))
                if name == "missing":
                    changed["observed_origins"] = []
                elif name == "extra":
                    changed["observed_origins"][0]["attestation_origins"] = [self.fix]
                elif name == "unknown":
                    changed["supersedes"][0]["digest"] = "0" * 64
                else:
                    changed["supersedes"].append(changed["supersedes"][0])
                payload = provenance.canonical(changed)
                path = Path(provenance.fix_directory("fixture", self.fix)) / (
                    provenance.sha(payload) + ".record"
                )
                path.write_bytes(payload + b"\n")
                self.commit_record(str(path))
                with self.assertRaises(ValueError):
                    provenance.check_subject_exceptions(self.path, "main")

    def test_canonical_schema_rejects_invalid_values_and_preserves_unicode(self):
        path = self.authorize()
        value = json.loads(Path(path).read_bytes())
        value["reason"] = "Réparer λ"
        raw = provenance.canonical(value) + b"\n"
        self.assertIn("Réparer λ".encode(), raw)
        self.assertEqual(provenance.parse(raw, "record"), value)
        self.assertNotEqual(provenance.sha(provenance.canonical(value)), Path(path).stem)
        for change in (
            {"schema": True},
            {"schema": 2},
            {"reason": ""},
            {"reason": "line\nbreak"},
            {"fix_oid": self.fix[:8]},
            {"fix_oid": self.fix.upper()},
            {"criterion": "T1:0"},
            {"criterion_sha256": "0" * 63},
            {"fix_session": "session/fix"},
            {"supersedes": {}},
            {
                "observed_origins": [
                    {"digest": "0" * 64, "authorisation_origins": [], "attestation_origins": []}
                ]
            },
            {"unexpected": "value"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                provenance.parse(provenance.canonical({**value, **change}) + b"\n", "record")
        missing = dict(value)
        del missing["reason"]
        with self.assertRaises(ValueError):
            provenance.parse(provenance.canonical(missing) + b"\n", "record")
        with self.assertRaises(ValueError):
            provenance.parse(b"\xff\n", "record")

    def test_evidence_commands_reject_unicode_line_and_paragraph_separators(self):
        for separator in ("\u2028", "\u2029"):
            with (
                self.subTest(kind="authorisation", separator=separator),
                self.assertRaisesRegex(ValueError, "single-line"),
            ):
                provenance.authorise(
                    self.path,
                    self.fix,
                    self.main,
                    self.fp,
                    "Maintainer",
                    "refs/heads/session/fix",
                    "first" + separator + "second",
                    "T1:1",
                    [],
                )
            self.assertFalse(Path("specification/plans/fix-authorisations").exists())
        record = provenance.authorise(
            self.path,
            self.fix,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/fix",
            "Réparer λ",
            "T1:1",
            [],
        )
        self.assertEqual(
            provenance.parse(Path(record).read_bytes(), "record")["reason"], "Réparer λ"
        )
        self.commit_record(record)
        self.git("switch", "-c", "session/unicode-verifier")
        for separator in ("\u2028", "\u2029"):
            with (
                self.subTest(kind="attestation", separator=separator),
                self.assertRaisesRegex(ValueError, "single-line"),
            ):
                provenance.attest(
                    self.path,
                    self.fix,
                    Path(record).stem,
                    "Review" + separator + "er",
                    "Model",
                    "refs/heads/session/unicode-verifier",
                )
            self.assertFalse(Path(record).with_suffix(".attestation").exists())
        attestation = provenance.attest(
            self.path,
            self.fix,
            Path(record).stem,
            "Réviseur λ",
            "Model",
            "refs/heads/session/unicode-verifier",
        )
        self.assertEqual(
            provenance.parse(Path(attestation).read_bytes(), "attestation")["agent"], "Réviseur λ"
        )

    def test_publication_does_not_replace_competitor_or_symlink(self):
        parent = Path("specification/plans/fix-authorisations/fixture")
        parent.mkdir(parents=True)
        target = parent / "entry.record"
        target.write_bytes(b"competitor")
        before = target.stat().st_mode
        with self.assertRaisesRegex(ValueError, "without overwriting"):
            provenance.published(str(target), b"payload\n")
        self.assertEqual(target.read_bytes(), b"competitor")
        self.assertEqual(target.stat().st_mode, before)
        self.assertEqual(list(parent.iterdir()), [target])
        target.unlink()
        outside = Path("outside")
        outside.write_bytes(b"safe")
        target.symlink_to(outside.absolute())
        with self.assertRaises(ValueError):
            provenance.published(str(target), b"payload\n")
        self.assertEqual(outside.read_bytes(), b"safe")

    def test_competitor_created_immediately_before_link_is_preserved(self):
        real_link = os.link
        for suffix in (".record", ".attestation"):
            target = Path("specification/plans/fix-authorisations/fixture/entry" + suffix)

            def race(src, dst, **kwargs):
                fd = os.open(
                    dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=kwargs["dst_dir_fd"]
                )
                os.write(fd, b"competitor")
                os.close(fd)
                return real_link(src, dst, **kwargs)

            with (
                self.subTest(suffix=suffix),
                patch.object(provenance.os, "link", side_effect=race),
                self.assertRaises(ValueError),
            ):
                provenance.published(str(target), b"payload\n")
            self.assertEqual(target.read_bytes(), b"competitor")
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(list(target.parent.iterdir()), [target])
            target.unlink()

    def test_failed_write_or_link_leaves_no_partial_evidence(self):
        for suffix in (".record", ".attestation"):
            for function in ("fsync", "link"):
                target = Path("specification/plans/fix-authorisations/fixture/entry" + suffix)
                with (
                    self.subTest(suffix=suffix, function=function),
                    patch.object(
                        provenance.os,
                        function,
                        side_effect=OSError("fixture unsupported operation"),
                    ),
                    self.assertRaisesRegex(ValueError, "without overwriting"),
                ):
                    provenance.published(str(target), b"payload\n")
                self.assertFalse(target.exists())
                self.assertEqual(list(target.parent.iterdir()), [])

    def test_missing_nofollow_capability_fails_before_publication(self):
        real_hasattr = builtins.hasattr
        for suffix in (".record", ".attestation"):
            target = Path("specification/plans/fix-authorisations/fixture/entry" + suffix)

            def without_nofollow(obj, name):
                return (
                    False
                    if obj is provenance.os and name == "O_NOFOLLOW"
                    else real_hasattr(obj, name)
                )

            with (
                self.subTest(suffix=suffix),
                patch.object(provenance, "hasattr", without_nofollow, create=True),
            ):
                with self.assertRaisesRegex(ValueError, "unavailable"):
                    provenance.published(str(target), b"payload\n")
            self.assertFalse(target.exists())

    def test_unsupported_descriptor_link_fails_actionably_without_partial_file(self):
        for suffix in (".record", ".attestation"):
            target = Path("specification/plans/fix-authorisations/fixture/entry" + suffix)
            with (
                self.subTest(suffix=suffix),
                patch.object(
                    provenance.os,
                    "link",
                    side_effect=NotImplementedError("descriptor-relative link unavailable"),
                ),
                self.assertRaisesRegex(ValueError, "without overwriting.*unavailable"),
            ):
                provenance.published(str(target), b"payload\n")
            self.assertFalse(target.exists())
            self.assertEqual(list(target.parent.iterdir()), [])

    def test_symlinked_parent_is_rejected(self):
        outside = Path("outside")
        outside.mkdir()
        Path("unsafe").symlink_to(outside.absolute(), target_is_directory=True)
        with self.assertRaises(ValueError):
            provenance.published("unsafe/example.record", b"payload\n")
        self.assertEqual(list(outside.iterdir()), [])

    def test_concurrent_processes_publish_exactly_one_complete_record(self):
        path = self.authorize()
        payload = Path(path).read_bytes()
        Path(path).unlink()
        context = multiprocessing.get_context("fork")
        for suffix in (".record", ".attestation"):
            target = str(Path(path).with_suffix(suffix))
            if suffix == ".attestation":
                payload = (
                    provenance.canonical(
                        {
                            "schema": 1,
                            "slug": "fixture",
                            "fix_oid": self.fix,
                            "authorisation_commit_oid": self.fix,
                            "authorisation_sha256": Path(path).stem,
                            "agent": "Reviewer",
                            "model": "Model",
                            "session": "refs/heads/session/auditor",
                        }
                    )
                    + b"\n"
                )
            barrier = context.Barrier(2)
            results = context.Queue()
            processes = [
                context.Process(
                    target=publish_concurrently, args=(target, payload, barrier, results)
                )
                for _ in range(2)
            ]
            for process in processes:
                process.start()
            for process in processes:
                process.join(timeout=15)
                self.assertFalse(process.is_alive())
                self.assertEqual(process.exitcode, 0)
            self.assertEqual(sorted(results.get(timeout=5) for _ in processes), ["ok", "refused"])
            self.assertEqual(Path(target).read_bytes(), payload)
            self.assertEqual(provenance.parse(payload, suffix[1:])["fix_oid"], self.fix)

    def test_observed_temp_replacement_is_not_removed(self):
        real_stat = os.stat
        for suffix, replacement_on in (
            (suffix, n) for suffix in (".record", ".attestation") for n in (1, 2)
        ):
            target = Path("specification/plans/fix-authorisations/fixture/entry" + suffix)
            if target.exists():
                target.unlink()
            calls = []

            def replace_at_observation(name, *args, **kwargs):
                if isinstance(name, str) and name.startswith(".fix-provenance-"):
                    calls.append(name)
                    if len(calls) == replacement_on:
                        os.unlink(name, dir_fd=kwargs["dir_fd"])
                        fd = os.open(
                            name,
                            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                            0o600,
                            dir_fd=kwargs["dir_fd"],
                        )
                        os.write(fd, b"replacement")
                        os.close(fd)
                return real_stat(name, *args, **kwargs)

            with (
                self.subTest(suffix=suffix, replacement_on=replacement_on),
                patch.object(provenance.os, "stat", side_effect=replace_at_observation),
            ):
                with self.assertRaisesRegex(ValueError, "replaced"):
                    provenance.published(str(target), b"payload\n")
            replacement = target.parent / calls[-1]
            self.assertEqual(replacement.read_bytes(), b"replacement")
            self.assertEqual(replacement.stat().st_mode & 0o777, 0o600)
            replacement.unlink()
            self.assertEqual(target.exists(), replacement_on == 2)

    def test_advanced_main_requires_explicit_supersession_and_new_attestation(self):
        old_path = self.authorize()
        self.commit_record(old_path)
        old_attestation = self.attest(old_path)
        self.commit_record(old_attestation)
        old_record_bytes = Path(old_path).read_bytes()
        old_attestation_bytes = Path(old_attestation).read_bytes()
        self.git("switch", "main")
        Path("main-update").write_text("new base\n")
        self.git("add", "--", "main-update")
        self.git("commit", "-m", "update main")
        self.main = self.git("rev-parse", "main")
        self.git("switch", "session/auditor")
        self.git("merge", "--no-edit", "main")
        with self.assertRaisesRegex(ValueError, "stale"):
            provenance.check_subject_exceptions(self.path, "main")
        old_digest = Path(old_path).stem
        with self.assertRaisesRegex(ValueError, "supersede"):
            self.authorize()
        new_path = self.authorize([old_digest])
        self.commit_record(new_path)
        with self.assertRaisesRegex(ValueError, "attestation"):
            provenance.check_subject_exceptions(self.path, "main")
        self.git("switch", "-c", "session/auditor2")
        new_attestation = provenance.attest(
            self.path,
            self.fix,
            Path(new_path).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/auditor2",
        )
        self.commit_record(new_attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.assertEqual(Path(old_path).read_bytes(), old_record_bytes)
        self.assertEqual(Path(old_attestation).read_bytes(), old_attestation_bytes)

    def test_reapproved_plan_requires_new_authorisation_and_attestation(self):
        old = self.authorize()
        self.commit_record(old)
        old_attestation = self.attest(old)
        self.commit_record(old_attestation)
        before_main = self.main
        text = review.substitute_metadata(
            self.path.read_text(),
            status="draft",
            reviewer="—",
            verified="—",
            decision="pending",
            digest="—",
        ).replace("- [x] Done", "- [x] Done under revised approval")
        self.path.write_text(text)
        index = Path("specification/plans/README.md")
        index.write_text(index.read_text().replace("| implemented |", "| draft |"))
        review.record(self.path, "submit", "Author", "Model", "")
        review.record(self.path, "approve", "Reviewer2", "Model", "revised")
        with patch(
            "sys.argv",
            [
                "task_gate",
                str(self.path),
                "--mark-implemented",
                "--agent",
                "Builder",
                "--model",
                "Model",
            ],
        ):
            self.assertEqual(task_gate.main(), 0)
        self.git("add", "--", str(self.path), str(index))
        self.git("commit", "-m", "fixture review: reapprove criterion")
        self.assertEqual(self.git("rev-parse", "main"), before_main)
        with self.assertRaisesRegex(ValueError, "approval or criterion"):
            provenance.check_subject_exceptions(self.path, "main")
        self.fp = review.metadata(self.path.read_text())["digest"]
        successor = self.authorize([Path(old).stem])
        self.commit_record(successor)
        with self.assertRaisesRegex(ValueError, "attestation"):
            provenance.check_subject_exceptions(self.path, "main")
        self.git("switch", "-c", "session/reapproved-review")
        attestation = provenance.attest(
            self.path,
            self.fix,
            Path(successor).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/reapproved-review",
        )
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_duplicate_origins_require_append_only_successor(self):
        old_path = self.authorize()
        contents = Path(old_path).read_bytes()
        self.commit_record(old_path)
        first_origin = self.git("rev-parse", "HEAD")
        self.git("switch", "-c", "session/independent", self.fix)
        Path(old_path).parent.mkdir(parents=True, exist_ok=True)
        Path(old_path).write_bytes(contents)
        self.git("config", "user.name", "Independent fixture")
        self.commit_record(old_path)
        second_origin = self.git("rev-parse", "HEAD")
        self.git("merge", "--no-edit", "session/fix")
        with self.assertRaisesRegex(ValueError, "ambiguous origins"):
            provenance.check_subject_exceptions(self.path, "main")
        successor = self.authorize([Path(old_path).stem])
        payload = json.loads(Path(successor).read_bytes())
        self.assertEqual(
            payload["supersedes"][0]["authorisation_origins"], sorted([first_origin, second_origin])
        )
        self.commit_record(successor)
        self.git("switch", "-c", "session/auditor3")
        attestation = provenance.attest(
            self.path,
            self.fix,
            Path(successor).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/auditor3",
        )
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.assertEqual(Path(old_path).read_bytes(), contents)

    def test_divergent_formatter_settings_produce_identical_authorisation_blobs(self):
        node_modules = link_fixture_prettier(WORKFLOW_ROOT)
        Path(".gitignore").write_text("/.agent-workflow/\n/node_modules/\n")
        Path(".githooks").mkdir()
        shutil.copy2(WORKFLOW_ROOT / ".githooks/pre-commit", ".githooks/pre-commit")
        self.git("config", "core.hooksPath", ".githooks")
        self.git("add", "--", ".gitignore", ".githooks/pre-commit")
        self.git("commit", "-m", "fixture review: install real hook")
        common = self.git("rev-parse", "HEAD")
        root = Path.cwd()
        left_worktree, right_worktree = root / "left-worktree", root / "right-worktree"
        self.git("worktree", "add", "-b", "session/config-left", str(left_worktree), common)
        self.git("worktree", "add", "-b", "session/config-right", str(right_worktree), common)
        try:
            os.chdir(left_worktree)
            Path("node_modules").symlink_to(node_modules, target_is_directory=True)
            Path(".prettierrc").write_text('{"singleQuote":true}\n')
            self.git("add", "--", ".prettierrc")
            self.git("commit", "-m", "fixture review: left formatter settings")
            left = self.authorize()
            left_bytes = Path(left).read_bytes()
            self.commit_record(left)
            os.chdir(right_worktree)
            Path("node_modules").symlink_to(node_modules, target_is_directory=True)
            Path(".prettierrc").write_text('{"singleQuote":false}\n')
            self.git("add", "--", ".prettierrc")
            self.git("commit", "-m", "fixture review: right formatter settings")
            right = self.authorize()
            self.assertEqual(left, right)
            self.assertEqual(Path(right).read_bytes(), left_bytes)
            self.commit_record(right)
        finally:
            os.chdir(root)
        self.git("merge", "--no-ff", "--no-edit", "session/config-left")
        result = subprocess.run(
            ["git", "merge", "--no-commit", "--no-ff", "session/config-right"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(
            result.returncode, 0, "formatter configs should produce a normal merge conflict"
        )
        self.assertEqual(self.git("diff", "--name-only", "--diff-filter=U"), ".prettierrc")
        Path(".prettierrc").write_text('{"singleQuote":false}\n')
        self.git("add", "--", ".prettierrc")
        self.git("commit", "--no-edit")
        self.assertEqual(Path(left).read_bytes(), left_bytes)
        with self.assertRaisesRegex(ValueError, "ambiguous origins"):
            provenance.check_subject_exceptions(self.path, "main")
        successor = self.authorize([Path(left).stem])
        self.commit_record(successor)
        self.git("switch", "-c", "session/config-review")
        attestation = provenance.attest(
            self.path,
            self.fix,
            Path(successor).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/config-review",
        )
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_divergent_heads_require_complete_explicit_supersession(self):
        first = self.authorize()
        self.commit_record(first)
        self.git("switch", "-c", "session/other-root", self.fix)
        second = provenance.authorise(
            self.path,
            self.fix,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/fix",
            "a different decision",
            "T1:1",
            [],
        )
        self.commit_record(second)
        self.git("merge", "--no-edit", "session/fix")
        with self.assertRaisesRegex(ValueError, "exactly one"):
            provenance.check_subject_exceptions(self.path, "main")
        for supplied in ([], [Path(first).stem], [Path(first).stem, Path(first).stem], ["0" * 64]):
            with self.subTest(supplied=supplied), self.assertRaisesRegex(ValueError, "supersede"):
                self.authorize(supplied)
        successor = self.authorize([Path(first).stem, Path(second).stem])
        value = json.loads(Path(successor).read_bytes())
        self.assertEqual(
            {entry["digest"] for entry in value["supersedes"]},
            {Path(first).stem, Path(second).stem},
        )
        self.commit_record(successor)
        self.git("switch", "-c", "session/reconciled-review")
        attestation = provenance.attest(
            self.path,
            self.fix,
            Path(successor).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/reconciled-review",
        )
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_merge_commit_cannot_be_authorised_as_a_fix(self):
        self.git("switch", "-c", "session/merge-side")
        Path("side.txt").write_text("side\n")
        self.git("add", "--", "side.txt")
        self.git("commit", "-m", "side commit")
        self.git("switch", "session/fix")
        Path("other.txt").write_text("other\n")
        self.git("add", "--", "other.txt")
        self.git("commit", "-m", "other commit")
        self.git("merge", "--no-edit", "session/merge-side")
        merge = self.git("rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "single-parent"):
            provenance.authorise(
                self.path,
                merge,
                self.main,
                self.fp,
                "Maintainer",
                "refs/heads/session/fix",
                "repair",
                "T1:1",
                [],
            )
        self.assertFalse(Path("specification/plans/fix-authorisations").exists())

    def test_cherry_picked_fix_cannot_reuse_original_commit_evidence(self):
        record = self.authorize()
        self.commit_record(record)
        record_commit = self.git("rev-parse", "HEAD")
        attestation = self.attest(record)
        self.commit_record(attestation)
        attestation_commit = self.git("rev-parse", "HEAD")
        self.git("switch", "-c", "session/cherry-pick", "plan/fixture")
        self.git("config", "user.name", "Cherry-pick fixture")
        self.git("cherry-pick", self.fix)
        copied_fix = self.git("rev-parse", "HEAD")
        self.assertNotEqual(copied_fix, self.fix)
        self.git("cherry-pick", record_commit)
        self.git("cherry-pick", attestation_commit)
        with self.assertRaisesRegex(ValueError, "not reachable"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_late_historical_origin_requires_new_successor(self):
        old_path = self.authorize()
        contents = Path(old_path).read_bytes()
        self.commit_record(old_path)
        old_attestation = self.attest(old_path)
        self.commit_record(old_attestation)
        self.git("switch", "-c", "session/duplicate", self.fix)
        Path(old_path).parent.mkdir(parents=True, exist_ok=True)
        Path(old_path).write_bytes(contents)
        self.git("config", "user.name", "Duplicate fixture")
        self.commit_record(old_path)
        self.git("merge", "--no-edit", "session/auditor")
        successor = self.authorize([Path(old_path).stem])
        self.commit_record(successor)
        self.git("switch", "-c", "session/successor-review")
        attestation = provenance.attest(
            self.path,
            self.fix,
            Path(successor).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/successor-review",
        )
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.git("switch", "-c", "session/late-origin", self.fix)
        Path(old_path).parent.mkdir(parents=True, exist_ok=True)
        Path(old_path).write_bytes(contents)
        self.git("config", "user.name", "Late fixture")
        self.commit_record(old_path)
        self.git("switch", "session/successor-review")
        self.git("merge", "--no-edit", "session/late-origin")
        with self.assertRaisesRegex(ValueError, "stale"):
            provenance.check_subject_exceptions(self.path, "main")
        final = self.authorize([Path(successor).stem])
        self.commit_record(final)
        self.git("switch", "-c", "session/final-review")
        final_attestation = provenance.attest(
            self.path,
            self.fix,
            Path(final).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/final-review",
        )
        self.commit_record(final_attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_duplicate_attestation_origins_require_new_successor(self):
        path = self.authorize()
        self.commit_record(path)
        authorisation_commit = self.git("rev-parse", "HEAD")
        attestation = self.attest(path)
        contents = Path(attestation).read_bytes()
        self.commit_record(attestation)
        first = self.git("rev-parse", "HEAD")
        self.git("switch", "-c", "session/duplicate-attestation", authorisation_commit)
        Path(attestation).parent.mkdir(parents=True, exist_ok=True)
        Path(attestation).write_bytes(contents)
        self.git("config", "user.name", "Independent attestation fixture")
        self.commit_record(attestation)
        second = self.git("rev-parse", "HEAD")
        self.git("merge", "--no-edit", "session/auditor")
        with self.assertRaisesRegex(ValueError, "attestation origin"):
            provenance.check_subject_exceptions(self.path, "main")
        successor = self.authorize([Path(path).stem])
        payload = json.loads(Path(successor).read_bytes())
        self.assertEqual(payload["supersedes"][0]["attestation_origins"], sorted([first, second]))
        self.commit_record(successor)
        self.git("switch", "-c", "session/attestation-review")
        next_attestation = provenance.attest(
            self.path,
            self.fix,
            Path(successor).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/attestation-review",
        )
        self.commit_record(next_attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_divergent_formatter_settings_produce_identical_attestation_blobs(self):
        node_modules = link_fixture_prettier(WORKFLOW_ROOT)
        Path(".gitignore").write_text("/.agent-workflow/\n/node_modules/\n")
        Path(".githooks").mkdir()
        shutil.copy2(WORKFLOW_ROOT / ".githooks/pre-commit", ".githooks/pre-commit")
        self.git("config", "core.hooksPath", ".githooks")
        self.git("add", "--", ".gitignore", ".githooks/pre-commit")
        self.git("commit", "-m", "fixture review: install real hook")
        record = self.authorize()
        self.commit_record(record)
        common = self.git("rev-parse", "HEAD")
        plan_tip = self.git("rev-parse", "plan/fixture")
        root = Path.cwd()
        created = []
        for name, setting in (("left", "true"), ("right", "false")):
            clone = root / ("clone-" + name)
            self.git("clone", str(root), str(clone))
            try:
                os.chdir(clone)
                self.git("config", "user.email", "fixture@example.invalid")
                self.git("config", "user.name", "Fixture " + name)
                self.git("config", "core.hooksPath", ".githooks")
                self.git("update-ref", "refs/heads/main", self.main)
                self.git("branch", "plan/fixture", plan_tip)
                self.git("switch", "-c", "session/shared-auditor", common)
                Path("node_modules").symlink_to(node_modules, target_is_directory=True)
                Path(".prettierrc").write_text('{"singleQuote":' + setting + "}\n")
                self.git("add", "--", ".prettierrc")
                self.git("commit", "-m", "fixture review: " + name + " formatter settings")
                attestation = provenance.attest(
                    self.path,
                    self.fix,
                    Path(record).stem,
                    "Reviewer",
                    "Model",
                    "refs/heads/session/shared-auditor",
                )
                payload = Path(attestation).read_bytes()
                self.commit_record(attestation)
                created.append((clone, self.git("rev-parse", "HEAD"), attestation, payload))
            finally:
                os.chdir(root)
        self.assertEqual(created[0][2:], created[1][2:])
        for number, (clone, tip, _, _) in enumerate(created):
            self.git("fetch", str(clone), tip)
            self.git("branch", f"session/imported-attestation-{number}", "FETCH_HEAD")
        self.git("merge", "--no-ff", "--no-edit", "session/imported-attestation-0")
        result = subprocess.run(
            ["git", "merge", "--no-commit", "--no-ff", "session/imported-attestation-1"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(
            result.returncode, 0, "formatter configs should produce a normal merge conflict"
        )
        self.assertEqual(self.git("diff", "--name-only", "--diff-filter=U"), ".prettierrc")
        Path(".prettierrc").write_text('{"singleQuote":false}\n')
        self.git("add", "--", ".prettierrc")
        self.git("commit", "--no-edit")
        self.assertEqual(Path(created[0][2]).read_bytes(), created[0][3])
        with self.assertRaisesRegex(ValueError, "attestation origin"):
            provenance.check_subject_exceptions(self.path, "main")
        successor = self.authorize([Path(record).stem])
        self.commit_record(successor)
        self.git("switch", "-c", "session/config-attestation-review")
        final = provenance.attest(
            self.path,
            self.fix,
            Path(successor).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/config-attestation-review",
        )
        self.commit_record(final)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})

    def test_stale_historical_head_cannot_gain_attestation_before_supersession(self):
        first = self.authorize()
        first_bytes = Path(first).read_bytes()
        self.commit_record(first)
        successor = self.authorize([Path(first).stem])
        self.commit_record(successor)
        self.git("switch", "-c", "session/late-duplicate", self.fix)
        Path(first).parent.mkdir(parents=True, exist_ok=True)
        Path(first).write_bytes(first_bytes)
        self.git("config", "user.name", "Late duplicate fixture")
        self.commit_record(first)
        self.git("merge", "--no-edit", "session/fix")
        self.git("switch", "-c", "session/stale-attestor")
        with self.assertRaisesRegex(ValueError, "stale"):
            provenance.attest(
                self.path,
                self.fix,
                Path(successor).stem,
                "Reviewer",
                "Model",
                "refs/heads/session/stale-attestor",
            )

        # A hand-crafted record must not make an historically stale attestation
        # valid merely by superseding it later.
        successor_origin = provenance.evidence_history("HEAD", successor, self.fix)[0]
        attestation_path = str(Path(successor).with_suffix(".attestation"))
        value = {
            "schema": 1,
            "slug": "fixture",
            "fix_oid": self.fix,
            "authorisation_commit_oid": successor_origin,
            "authorisation_sha256": Path(successor).stem,
            "agent": "Reviewer",
            "model": "Model",
            "session": "refs/heads/session/stale-attestor",
        }
        Path(attestation_path).write_bytes(provenance.canonical(value) + b"\n")
        self.commit_record(attestation_path)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.authorize([Path(successor).stem])

    def test_real_hook_and_landing_preserve_canonical_evidence(self):
        prettier = link_fixture_prettier(WORKFLOW_ROOT) / ".bin/prettier"
        self.assertEqual(
            subprocess.run(
                [str(prettier), "--version"], capture_output=True, text=True, check=True
            ).stdout.strip(),
            "3.10.1",
        )
        Path(".gitignore").write_text("/.agent-workflow/\n/node_modules/\n")
        Path(".prettierrc").write_text("{}\n")
        Path(".githooks").mkdir()
        shutil.copy2(WORKFLOW_ROOT / ".githooks/pre-commit", ".githooks/pre-commit")
        land_script = WORKFLOW_ROOT / "global-skills/implement/scripts/git_land.py"
        Path("package.json").write_text(
            json.dumps({"scripts": {"git:land": f'python3 "{land_script}" land'}}) + "\n"
        )
        self.git("config", "core.hooksPath", ".githooks")
        Path("exercise.json").write_text('{"check":true}\n')
        self.git(
            "add",
            "--",
            ".gitignore",
            ".prettierrc",
            ".githooks/pre-commit",
            "exercise.json",
            "package.json",
        )
        self.git("commit", "-m", "fixture review: install real formatter")
        self.assertEqual(Path("exercise.json").read_text(), '{ "check": true }\n')
        self.assertEqual(self.git("show", "HEAD:exercise.json"), '{ "check": true }')
        path = self.authorize()
        record = Path(path).read_bytes()
        self.commit_record(path)
        self.assertEqual(self.git("show", f"HEAD:{path}").encode() + b"\n", record)
        attestation_path = self.attest(path)
        attestation = Path(attestation_path).read_bytes()
        self.commit_record(attestation_path)
        self.assertEqual(self.git("show", f"HEAD:{attestation_path}").encode() + b"\n", attestation)
        Path("second.txt").write_text("another authorised correction\n")
        self.git("add", "--", "second.txt")
        self.git("commit", "-m", "fix: second authorised example")
        second_oid = self.git("rev-parse", "HEAD")
        second_path = provenance.authorise(
            self.path,
            second_oid,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/auditor",
            "second correction",
            "T1:1",
            [],
        )
        second_record = Path(second_path).read_bytes()
        self.commit_record(second_path)
        self.git("switch", "-c", "session/second-independent-verifier")
        second_attestation_path = provenance.attest(
            self.path,
            second_oid,
            Path(second_path).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/second-independent-verifier",
        )
        second_attestation = Path(second_attestation_path).read_bytes()
        self.commit_record(second_attestation_path)
        for evidence_path, contents in (
            (path, record),
            (attestation_path, attestation),
            (second_path, second_record),
            (second_attestation_path, second_attestation),
        ):
            self.assertEqual(contents, provenance.canonical(json.loads(contents)) + b"\n")
            self.assertEqual(self.git("show", f"HEAD:{evidence_path}").encode() + b"\n", contents)
            self.assertTrue(
                self.git("ls-tree", "HEAD", "--", evidence_path).startswith("100644 blob ")
            )
            self.assertEqual(
                self.git("rev-parse", f"HEAD:{evidence_path}"),
                self.git("hash-object", evidence_path),
            )
        self.assertEqual(close_plan.commit_errors(self.path), [])
        result = subprocess.run(
            ["bun", "run", "git:land", "plan/fixture"], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git("rev-parse", "plan/fixture"), self.git("rev-parse", "HEAD"))
        self.assertEqual(Path(path).read_bytes(), record)
        self.assertEqual(Path(attestation_path).read_bytes(), attestation)
        self.assertEqual(Path(second_path).read_bytes(), second_record)
        self.assertEqual(Path(second_attestation_path).read_bytes(), second_attestation)
        Path("unrecorded.txt").write_text("not authorised\n")
        self.git("add", "--", "unrecorded.txt")
        self.git("commit", "-m", "fix: extra unrecorded correction")
        self.assertIn(
            "Invalid commit subject: fix: extra unrecorded correction",
            close_plan.commit_errors(self.path),
        )

    def test_committed_custom_hook_reformat_is_not_attestable(self):
        Path(".githooks").mkdir()
        hook = Path(".githooks/pre-commit")
        hook.write_text(
            "#!/usr/bin/env python3\n"
            "import json, pathlib, subprocess\n"
            "for name in subprocess.check_output(['git', 'diff', '--cached', '--name-only'], text=True).splitlines():\n"
            "    if name.endswith(('.record', '.attestation')):\n"
            "        path = pathlib.Path(name)\n"
            "        path.write_text(json.dumps(json.loads(path.read_text()), indent=2) + '\\n')\n"
            "        subprocess.run(['git', 'add', '--', name], check=True)\n"
        )
        hook.chmod(0o755)
        self.git("config", "core.hooksPath", ".githooks")
        path = self.authorize()
        self.commit_record(path)
        self.git("switch", "-c", "session/auditor")
        with self.assertRaisesRegex(ValueError, "Noncanonical"):
            provenance.attest(
                self.path,
                self.fix,
                Path(path).stem,
                "Reviewer",
                "Model",
                "refs/heads/session/auditor",
            )

    def test_custom_hook_reformatted_attestation_cannot_authorise_closure(self):
        path = self.authorize()
        self.commit_record(path)
        attestation = self.attest(path)
        Path(".githooks").mkdir()
        hook = Path(".githooks/pre-commit")
        hook.write_text(
            "#!/usr/bin/env python3\n"
            "import json, pathlib, subprocess\n"
            "for name in subprocess.check_output(['git', 'diff', '--cached', '--name-only'], text=True).splitlines():\n"
            "    if name.endswith('.attestation'):\n"
            "        path = pathlib.Path(name)\n"
            "        path.write_text(json.dumps(json.loads(path.read_text()), indent=2) + '\\n')\n"
            "        subprocess.run(['git', 'add', '--', name], check=True)\n"
        )
        hook.chmod(0o755)
        self.git("config", "core.hooksPath", ".githooks")
        self.commit_record(attestation)
        with self.assertRaisesRegex(ValueError, "Noncanonical"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_changed_committed_evidence_is_rejected(self):
        path = self.authorize()
        self.commit_record(path)
        attestation = self.attest(path)
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        value = json.loads(Path(path).read_bytes())
        value["reason"] = "different but canonical"
        Path(path).write_bytes(provenance.canonical(value) + b"\n")
        self.git("add", "--", path)
        self.git("commit", "-m", "fixture review: alter evidence")
        with self.assertRaises(ValueError):
            provenance.check_subject_exceptions(self.path, "main")

    def test_evidence_mode_change_and_deletion_readdition_are_rejected(self):
        path = self.authorize()
        self.commit_record(path)
        original = self.git("rev-parse", "HEAD")
        Path(path).chmod(0o755)
        self.git("add", "--", path)
        self.git("commit", "-m", "fixture review: change evidence mode")
        with self.assertRaisesRegex(ValueError, "mode-100644"):
            provenance.check_subject_exceptions(self.path, "main")
        self.git("switch", "-c", "session/deletion-fixture", original)
        content = Path(path).read_bytes()
        self.git("rm", "--", path)
        self.git("commit", "-m", "fixture review: delete evidence")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(content)
        self.commit_record(path)
        with self.assertRaisesRegex(ValueError, "changed, deleted"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_deleted_evidence_cannot_be_hidden_by_different_reauthorisation(self):
        record = self.authorize()
        self.commit_record(record)
        attestation = self.attest(record)
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.git("rm", "--", record, attestation)
        self.git("commit", "-m", "fixture review: delete evidence")
        with self.assertRaisesRegex(ValueError, "Missing committed evidence"):
            provenance.authorise(
                self.path,
                self.fix,
                self.main,
                self.fp,
                "Maintainer",
                "refs/heads/session/fix",
                "different reason after deletion",
                "T1:1",
                [],
            )
        with self.assertRaisesRegex(ValueError, "Missing committed evidence"):
            provenance.check_subject_exceptions(self.path, "main")
        self.assertFalse(Path(record).exists())
        self.assertFalse(Path(attestation).exists())

    def test_deleted_evidence_for_integrated_fix_still_fails_closed(self):
        record = self.authorize()
        self.commit_record(record)
        attestation = self.attest(record)
        self.commit_record(attestation)
        self.git("branch", "-f", "main", self.fix)
        self.git("rm", "--", record, attestation)
        self.git("commit", "-m", "fixture review: delete integrated evidence")
        with self.assertRaisesRegex(ValueError, "Missing committed evidence"):
            provenance.check_subject_exceptions(self.path, "main")

    def test_integrated_fix_does_not_authorise_a_new_fix(self):
        path = self.authorize()
        self.commit_record(path)
        attestation = self.attest(path)
        self.commit_record(attestation)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), {self.fix})
        self.git("branch", "-f", "main", self.fix)
        self.assertEqual(provenance.check_subject_exceptions(self.path, "main"), set())
        Path("another.txt").write_text("unrelated fix\n")
        self.git("add", "--", "another.txt")
        self.git("commit", "-m", "fix: unrelated after integration")
        self.assertIn(
            "Invalid commit subject: fix: unrelated after integration",
            close_plan.commit_errors(self.path),
        )

    def test_two_exact_fixes_have_independent_immutable_records(self):
        first = self.authorize()
        first_bytes = Path(first).read_bytes()
        self.commit_record(first)
        first_attestation = self.attest(first)
        first_attestation_bytes = Path(first_attestation).read_bytes()
        self.commit_record(first_attestation)
        Path("second.txt").write_text("second repair\n")
        self.git("add", "--", "second.txt")
        self.git("commit", "-m", "fix: second example")
        second_oid = self.git("rev-parse", "HEAD")
        second = provenance.authorise(
            self.path,
            second_oid,
            self.main,
            self.fp,
            "Maintainer",
            "refs/heads/session/auditor",
            "second criterion repair",
            "T1:1",
            [],
        )
        self.commit_record(second)
        self.git("switch", "-c", "session/second-review")
        second_attestation = provenance.attest(
            self.path,
            second_oid,
            Path(second).stem,
            "Reviewer",
            "Model",
            "refs/heads/session/second-review",
        )
        self.commit_record(second_attestation)
        self.assertEqual(
            provenance.check_subject_exceptions(self.path, "main"), {self.fix, second_oid}
        )
        self.assertEqual(close_plan.commit_errors(self.path), [])
        self.assertEqual(Path(first).read_bytes(), first_bytes)
        self.assertEqual(Path(first_attestation).read_bytes(), first_attestation_bytes)

    def test_repository_object_format_controls_oid_width(self):
        nested = Path("sha256-repo")
        nested.mkdir()
        result = subprocess.run(
            ["git", "init", "-b", "main", "--object-format=sha256", str(nested)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, f"Git SHA-256 fixture setup failed: {result.stderr}")
        before = Path.cwd()
        try:
            os.chdir(nested)
            self.assertEqual(provenance.oid_width(), 64)
            self.assertEqual(provenance.oid("a" * 64), "a" * 64)
            with self.assertRaises(ValueError):
                provenance.oid("a" * 40)
            with self.assertRaises(ValueError):
                provenance.oid("A" * 64)
            self.git("config", "user.email", "fixture@example.invalid")
            self.git("config", "user.name", "Fixture")
            Path(".gitignore").write_text("/.agent-workflow/\n")
            Path("specification/plans").mkdir(parents=True)
            target = Path("specification/plans/fixture.md")
            target.write_text(plan())
            Path("specification/plans/README.md").write_text(
                "| Plan | Status | Authors | Reviewer | Description |\n"
                "| --- | --- | --- | --- | --- |\n"
                "| [fixture](fixture.md) | draft | Author (Model) | — | fixture |\n"
            )
            self.git("add", "--", ".gitignore", "specification")
            self.git("commit", "-m", "import")
            self.git("switch", "-c", "plan/fixture")
            review.record(target, "submit", "Author", "Model", "")
            review.record(target, "approve", "Reviewer", "Model", "reviewed")
            content = (
                target.read_text()
                .replace("- [ ] Done", "- [x] Done")
                .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
            )
            target.write_text(content)
            with patch(
                "sys.argv",
                [
                    "task_gate",
                    str(target),
                    "--mark-implemented",
                    "--agent",
                    "Builder",
                    "--model",
                    "Model",
                ],
            ):
                self.assertEqual(task_gate.main(), 0)
            self.git("add", "--", "specification")
            self.git("commit", "-m", "fixture T1: implement")
            self.git("switch", "-c", "session/fix")
            Path("example.txt").write_text("fixed\n")
            self.git("add", "--", "example.txt")
            self.git("commit", "-m", "fix: sha256 example")
            fix, base = self.git("rev-parse", "HEAD"), self.git("rev-parse", "main")
            fingerprint = review.metadata(target.read_text())["digest"]
            record = provenance.authorise(
                target,
                fix,
                base,
                fingerprint,
                "Maintainer",
                "refs/heads/session/fix",
                "repair",
                "T1:1",
                [],
            )
            self.commit_record(record)
            self.git("switch", "-c", "session/sha256-review")
            attestation = provenance.attest(
                target,
                fix,
                Path(record).stem,
                "Reviewer",
                "Model",
                "refs/heads/session/sha256-review",
            )
            self.commit_record(attestation)
            self.assertEqual(len(fix), 64)
            self.assertEqual(provenance.check_subject_exceptions(target, "main"), {fix})
            self.assertEqual(close_plan.commit_errors(target), [])
        finally:
            os.chdir(before)


if __name__ == "__main__":
    unittest.main()
