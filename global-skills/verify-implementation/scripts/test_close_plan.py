"""Closure and archive tests in disposable git repositories."""

import contextlib
import hashlib
import io
import json
import os
import shlex
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import close_plan as close
import plan_operations
import plan_index
import request_records as records
import review_gate as review
import task_gate as tasks
import validate_plan

NOW = "2026-11-16T00:00:00Z"
WORKFLOW_ROOT = Path.cwd().resolve()
TESTED_SKILLS = Path(__file__).resolve().parents[2]


def primary_node_modules(workflow_root):
    common_dir = subprocess.check_output(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=workflow_root,
        text=True,
    ).strip()
    return Path(common_dir).parent / "node_modules"


def plan():
    return f"""# Fixture plan

**Status:** draft | **Updated:** {NOW}
**Authors:** Author (Model) | **Created:** {NOW}
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal
Goal.
## Scope
Scope.
## Codebase context
Context.
## Technical decisions
Decision.
## Specification changes
- [x] None
## Implementation tasks
### T1 — Implement
- **Depends on:** None
- **Risk:** routine
- **Likely files:** `a`
- **Must not touch:** None
- **Implementation:** Work.
- **Acceptance criteria:**
  - [ ] Done
- **Verification:** Check.
- **Progress:** [ ] Not started
## Verification and definition of done
- [x] Complete
## Risks and open questions
- **Blocking:** None
## Escalations
None.
## Review fixes
None.
## Implementation and verification log
| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| --- | --- | --- | --- |
| {NOW} | T1 | Builder (Model) | Done |
## Plan review history
| Reviewed (UTC) | Agent (model) | Decision | Findings |
| --- | --- | --- | --- |
## Change log
| When (UTC) | Change | Reason |
| --- | --- | --- |
"""


class CloseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.temp.name)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Fixture")
        Path(".gitignore").write_text("/.agent-workflow/\n")
        Path("specification/plans").mkdir(parents=True)
        self.path = Path("specification/plans/fixture.md")
        self.path.write_text(plan())
        Path("specification/plans/README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n| [fixture](fixture.md) | draft | Author (Model) | — | fixture |\n"
        )
        self.git("add", ".")
        self.git("commit", "-m", "import")
        self.git("switch", "-c", "plan/fixture")

    def tearDown(self):
        os.chdir(self.old)
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True)

    def ready(self):
        review.record(self.path, "submit", "Author", "Model", "")
        review.record(self.path, "approve", "Reviewer", "Model", "reviewed")

    def implement(self, subject="fixture T1: implement"):
        text = (
            self.path.read_text()
            .replace("- [ ] Done", "- [x] Done")
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
        )
        self.path.write_text(text)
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
            self.assertEqual(tasks.main(), 0)
        index = Path("specification/plans/README.md")
        self.assertIn("| implemented |", index.read_text())
        self.git("add", ".")
        self.git("commit", "-m", subject)

    def install_subject_wrapper(self):
        installation = tempfile.TemporaryDirectory(prefix="subject-exception-installed-")
        self.addCleanup(installation.cleanup)
        staged = Path(installation.name) / "skills"
        shutil.copytree(TESTED_SKILLS, staged, ignore=shutil.ignore_patterns("__pycache__"))
        script = staged / "verify-implementation/scripts/close_plan.py"
        Path("package.json").write_text(
            json.dumps({"scripts": {"plans:close": f"python3 {shlex.quote(str(script))}"}}) + "\n"
        )
        return script

    def subject_cli(self, command, *args, succeeds=True):
        if command == "close":
            args = (*args, "--agent", "Reviewer", "--model", "Model", "--summary", "subject audit")
        result = subprocess.run(
            ["bun", "run", "plans:close", command, str(self.path), *args],
            capture_output=True,
            text=True,
            timeout=90,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode == 0, succeeds, output)
        return output

    def subject_head(self):
        return self.git("rev-parse", "HEAD").stdout.strip()

    def subject_commit(self, subject, files):
        for name, content in files.items():
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        self.git("add", "--", *files)
        self.git("commit", "-m", subject)
        return self.subject_head()

    def subject_record_cli(self, candidate, *scope, succeeds=True):
        arguments = [
            "--commit",
            candidate,
            "--expect-main",
            self.git("rev-parse", "refs/heads/main").stdout.strip(),
            "--expect-plan-hash",
            review.metadata(self.path.read_text())["digest"],
            "--maintainer",
            "Maintainer",
            "--contributor",
            "Contributor",
            "--contributor-session",
            "refs/heads/session/subject-author",
            "--reason",
            "The mapped criterion covers the observed committed change",
        ]
        for item in scope:
            arguments.extend(("--scope", item))
        return self.subject_cli("record-subject-exception", *arguments, succeeds=succeeds)

    def subject_commit_record(self, output, marker, subject):
        path = Path(output.split(f"{marker}: ", 1)[1].splitlines()[0])
        self.git("add", "--", str(path))
        self.git("commit", "-m", subject)
        return path

    def subject_attest_cli(self, candidate, record):
        parent = self.git("rev-parse", f"{candidate}^").stdout.strip()
        self.git("--no-replace-objects", "diff", "--check", parent, candidate)
        return self.subject_commit_record(
            self.subject_cli(
                "attest-subject-exception",
                "--commit",
                candidate,
                "--approval",
                record.stem,
                "--expect-checked-head",
                self.subject_head(),
                "--agent",
                "Reviewer",
                "--model",
                "Model",
                "--session",
                self.git("symbolic-ref", "HEAD").stdout.strip(),
                "--independence",
                "Contributor and reviewer are separate fixture roles",
                "--scope-evidence",
                "Reviewed each hunk of a against T1:1",
                "--command",
                f"git --no-replace-objects diff --check {parent} {candidate}",
                "--evidence",
                "Focused diff check passed",
            ),
            "ATTESTED",
            "fixture review: attest subject exception",
        )

    def test_installed_subject_exception_closure_and_refusals(self):
        using = self.install_subject_wrapper()
        self.ready()
        self.implement(subject="fixture review: fixture without required subject")
        request = Path("specification/requests/2026-01-01-open-fixture.md")
        request_text = (
            "# Unrelated fixture request\n\n"
            f"**Status:** open | **Requested:** {NOW}\n"
            "**From:** fixture — Fixture (Model) | **Consumer plan:** —\n"
            "**Upstream plan:** —\n\n"
            "## Capability needed\n\nA separate capability.\n"
        )
        old_evidence = Path("specification/plans/fixture-verification.txt")
        self.subject_commit(
            "fixture review: preserve other verification and request",
            {str(request): request_text, str(old_evidence): "Previously recorded passing checks\n"},
        )
        self.git("switch", "-c", "session/subject-author")
        candidate = self.subject_commit("fix: generic in-scope implementation", {"a": "in scope\n"})
        original = self.git("show", "-s", "--format=%H%x00%P%x00%T%x00%s", candidate).stdout
        self.assertIn(str(using), self.subject_cli("record-subject-exception", "--help"))
        self.assertIn(
            "--expect-checked-head", self.subject_cli("attest-subject-exception", "--help")
        )
        self.assertIn("required", self.subject_cli("record-subject-exception", succeeds=False))

        archive = Path("specification/plans/archive/fixture.md")
        index = Path("specification/plans/README.md")

        def snapshot():
            return (
                self.subject_head(),
                self.git("--no-replace-objects", "status", "--porcelain").stdout,
                self.git("ls-files", "--stage").stdout,
                self.path.read_bytes(),
                index.read_bytes(),
                request.read_bytes(),
                old_evidence.read_bytes(),
                archive.exists(),
            )

        def refuses(expected, *flags, commands=("commits", "check", "close")):
            before = snapshot()
            for name in commands:
                self.assertIn(expected, self.subject_cli(name, *flags, succeeds=False))
                self.assertEqual(snapshot(), before)

        parent_and_tree = self.git("show", "-s", "--format=%P %T", candidate).stdout.split()
        fake = self.git(
            "commit-tree",
            parent_and_tree[1],
            "-p",
            parent_and_tree[0],
            "-m",
            "fixture review: fake",
        ).stdout.strip()
        self.git("replace", candidate, fake)
        refuses("Invalid commit subject: fix: generic in-scope implementation")
        self.git("replace", "-d", candidate)

        record = self.subject_commit_record(
            self.subject_record_cli(candidate, "T1:1=a"),
            "RECORDED",
            "fixture review: record subject exception",
        )
        refuses("needs one independent attestation")
        self.git("switch", "-c", "session/subject-verifier")
        attestation = self.subject_attest_cli(candidate, record)
        evidence = {record: record.read_bytes(), attestation: attestation.read_bytes()}
        refuses("Missing commit for T1")
        self.git("commit", "--allow-empty", "-m", "fixture T1: supply required task subject")
        verified = self.subject_head()
        main = self.git("rev-parse", "refs/heads/main").stdout.strip()
        stale_base = self.git(
            "commit-tree", f"{main}^{{tree}}", "-p", main, "-m", "docs: changed base"
        ).stdout.strip()
        self.git("branch", "-f", "main", stale_base)
        refuses("Stale subject exception main", "--base", verified)
        self.git("branch", "-f", "main", main)

        self.git("switch", "-c", "session/subject-blocker")
        self.subject_commit(
            "fixture review: keep verification open",
            {str(self.path): self.path.read_text().replace("- [x] Complete\n", "- [ ] Complete\n")},
        )
        self.assertIn("PASS", self.subject_cli("commits"))
        refuses("Unchecked item", commands=("check", "close"))

        self.git("switch", "-c", "session/mixed-file", verified)
        mixed = self.subject_commit(
            "docs: in-scope work with unrelated path",
            {"a": "changed a\n", "outside": "unrelated\n"},
        )
        self.assertIn(
            "exact changed path set", self.subject_record_cli(mixed, "T1:1=a", succeeds=False)
        )
        refuses(
            "Invalid commit subject: docs: in-scope work with unrelated path", commands=("commits",)
        )

        # An exact path list does not establish the semantic scope of new hunks.
        self.git("switch", "-c", "session/mixed-hunk", verified)
        context = "".join(f"retained fixture line {index}\n" for index in range(16))
        self.subject_commit(
            "fixture T1: seed the mixed hunk baseline",
            {"a": "in-scope baseline\n" + context + "unrelated baseline\n"},
        )
        mixed = self.subject_commit(
            "docs: unrelated hunk in same file",
            {"a": "updated in-scope line\n" + context + "unrelated hunk\n"},
        )
        patch_text = self.git("diff", "--unified=3", f"{mixed}^", mixed, "--", "a").stdout
        self.assertEqual(
            sum(line.startswith("@@ ") for line in patch_text.splitlines()), 2, patch_text
        )
        self.subject_commit_record(
            self.subject_record_cli(mixed, "T1:1=a"),
            "RECORDED",
            "fixture review: record subject exception",
        )
        refuses(
            "needs one independent attestation",
            "--base",
            self.subject_head(),
            commands=("commits",),
        )

        self.git("switch", "-c", "session/other-role", candidate)
        legacy = self.subject_commit_record(
            self.subject_cli(
                "authorize-fix",
                "--commit",
                candidate,
                "--expect-main",
                main,
                "--expect-plan-hash",
                review.metadata(self.path.read_text())["digest"],
                "--maintainer",
                "Maintainer",
                "--fix-session",
                "refs/heads/session/subject-author",
                "--criterion",
                "T1:1",
                "--reason",
                "Separate standalone classification",
            ),
            "RECORDED",
            "fixture review: record authorised fix",
        )
        self.git("switch", "-c", "session/other-review")
        self.subject_commit_record(
            self.subject_cli(
                "attest-fix",
                "--commit",
                candidate,
                "--authorisation",
                legacy.stem,
                "--agent",
                "Reviewer",
                "--model",
                "Model",
                "--session",
                "refs/heads/session/other-review",
            ),
            "ATTESTED",
            "fixture review: attest authorised fix",
        )
        self.git("merge", "--no-edit", "session/subject-verifier")
        refuses("Conflicting provenance role", commands=("commits", "check"))

        self.git("switch", "-c", "session/deleted-subject-evidence", verified)
        self.git("rm", "--", str(record), str(attestation))
        self.git("commit", "-m", "fixture review: delete the evidence pair")
        deleted = self.subject_head()
        hide_deletion = self.git(
            "commit-tree",
            f"{verified}^{{tree}}",
            "-p",
            verified,
            "-m",
            "fixture review: substituted",
        ).stdout.strip()
        self.git("replace", deleted, hide_deletion)
        refuses("Missing committed evidence", "--base", deleted)
        self.git("branch", "-f", "main", candidate)
        refuses("Missing committed evidence", "--base", deleted)
        self.git("replace", "-d", deleted)
        self.git("branch", "-f", "main", main)

        self.git("switch", "session/subject-verifier")
        self.assertEqual(self.subject_head(), verified)
        original_projection = close.archive_changes
        projections = 0

        def advance_before_apply(*args, **kwargs):
            nonlocal projections
            projected = original_projection(*args, **kwargs)
            projections += 1
            if projections == 2:
                self.git("branch", "-f", "main", stale_base)
            return projected

        before = snapshot()
        with patch.object(close, "archive_changes", side_effect=advance_before_apply):
            with self.assertRaisesRegex(
                ValueError, "Git refs changed during subject exception closure"
            ):
                close.close(self.path, "Reviewer", "Model", "blocked by a moved main")
        self.assertEqual(snapshot(), before)
        self.git("branch", "-f", "main", main)

        graph = self.git("log", "--format=%H%x00%P%x00%T%x00%s", "HEAD").stdout
        self.assertIn("PASS", self.subject_cli("commits"))
        self.assertIn("PASS", self.subject_cli("check"))
        self.assertIn("ARCHIVED", self.subject_cli("close"))
        self.assertTrue(archive.is_file())
        self.assertEqual(self.git("log", "--format=%H%x00%P%x00%T%x00%s", "HEAD").stdout, graph)
        self.assertEqual(
            self.git("show", "-s", "--format=%H%x00%P%x00%T%x00%s", candidate).stdout, original
        )
        self.assertEqual({path: path.read_bytes() for path in evidence}, evidence)
        self.assertEqual(request.read_text(), request_text)
        self.assertEqual(old_evidence.read_text(), "Previously recorded passing checks\n")

    def test_subject_wrapper_uses_original_objects_for_integrated_proof(self):
        self.install_subject_wrapper()
        pins = self.integrated_fixture()
        self.record_integration(*pins)
        path = "unlanded-product.txt"
        head = self.subject_commit(
            "fixture review: valid subject", {path: "outside closure scope\n"}
        )
        fake = self.git(
            "commit-tree",
            f"{head}^{{tree}}",
            "-p",
            f"{pins[1]}^",
            "-m",
            "fixture review: substituted landed tree",
        ).stdout.strip()
        self.git("replace", pins[1], fake)
        self.assertEqual(self.git("diff", "--name-only", f"{pins[1]}..HEAD").stdout, "")
        self.assertIn("PASS", self.subject_cli("commits"))
        plan_index_path = Path("specification/plans/README.md")
        archive = Path("specification/plans/archive/fixture.md")

        def archive_inputs():
            raw = "--no-replace-objects"
            return (
                self.git(raw, "rev-parse", "HEAD").stdout.strip(),
                self.git(raw, "ls-files", "--stage").stdout,
                self.git(raw, "status", "--porcelain", "--untracked-files=all").stdout,
                self.path.read_bytes(),
                plan_index_path.read_bytes(),
                Path(path).read_bytes(),
                archive.exists(),
            )

        before = archive_inputs()
        self.assertEqual(before[0], head)
        for command in ("check", "close"):
            output = self.subject_cli(command, "--integrated", *pins, succeeds=False)
            self.assertIn(
                "Integrated closure only accepts specification commits above main", output
            )
            self.assertEqual(archive_inputs(), before)
            self.assertFalse(archive.exists())

    def test_closure_rejects_evidence_fast_forward_after_discovery(self):
        self.install_subject_wrapper()
        self.ready()
        self.implement()
        initial = self.subject_head()
        main = self.git("rev-parse", "refs/heads/main").stdout.strip()
        self.git("switch", "-c", "session/subject-author")
        candidate = self.subject_commit("fix: fixture implementation", {"a": "approved fixture\n"})
        record = self.subject_commit_record(
            self.subject_record_cli(candidate, "T1:1=a"),
            "RECORDED",
            "fixture review: record subject exception",
        )
        self.git("switch", "-c", "session/subject-verifier")
        attestation = self.subject_attest_cli(candidate, record)
        verified = self.subject_head()
        evidence = {path: path.read_bytes() for path in (record, attestation)}
        self.assertIn("PASS", self.subject_cli("check"))
        self.git("switch", "-c", "session/closure-race", initial)

        advanced_main = self.git(
            "commit-tree", f"{main}^{{tree}}", "-p", main, "-m", "docs: concurrent main advance"
        ).stdout.strip()
        index = Path("specification/plans/README.md")
        plan_before, index_before = self.path.read_bytes(), index.read_bytes()
        staged = self.git("ls-files", "--stage").stdout
        archive = Path("specification/plans/archive/fixture.md")
        discovery = close.fix_provenance.has_subject_exceptions
        project = close.archive_changes
        projections = 0

        def discover_then_advance(head, slug):
            found = discovery(head, slug)
            self.assertEqual(head, initial)
            self.assertFalse(found)
            self.git("merge", "--ff-only", verified)
            return found

        def project_then_advance_main(*args, **kwargs):
            nonlocal projections
            result = project(*args, **kwargs)
            projections += 1
            if projections == 2:
                self.git("branch", "-f", "main", advanced_main)
            return result

        with patch.object(
            close.fix_provenance, "has_subject_exceptions", side_effect=discover_then_advance
        ):
            with patch.object(close, "archive_changes", side_effect=project_then_advance_main):
                with self.assertRaisesRegex(ValueError, "Git HEAD changed during closure"):
                    close.close(self.path, "Reviewer", "Model", "concurrent evidence and base")

        self.assertEqual(projections, 2)
        self.assertEqual(self.subject_head(), verified)
        self.assertEqual(self.git("rev-parse", "refs/heads/main").stdout.strip(), advanced_main)
        self.assertNotEqual(self.git("ls-files", "--stage").stdout, staged)
        self.assertEqual(
            self.git("write-tree").stdout.strip(),
            self.git("rev-parse", f"{verified}^{{tree}}").stdout.strip(),
        )
        self.assertEqual((self.path.read_bytes(), index.read_bytes()), (plan_before, index_before))
        self.assertEqual({path: path.read_bytes() for path in evidence}, evidence)
        self.assertEqual(self.git("status", "--porcelain").stdout.strip(), "")
        self.assertFalse(archive.exists())

    def test_subject_wrapper_blocks_shallow_or_grafted_history_before_proof(self):
        self.install_subject_wrapper()
        self.ready()
        self.implement()
        for metadata, expected in (
            (".git/shallow", "is shallow"),
            (".git/info/grafts", "without grafts"),
        ):
            with self.subTest(metadata=metadata):
                file = Path(metadata)
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(self.subject_head() + "\n")
                try:
                    for command in ("commits", "check", "close"):
                        self.assertIn(expected, self.subject_cli(command, succeeds=False))
                finally:
                    file.unlink()
        self.assertTrue(self.path.is_file())
        self.assertFalse(Path("specification/plans/archive/fixture.md").exists())

    def test_end_to_end_and_identity(self):
        review.record(self.path, "submit", "Author", "Model", "")
        review.record(self.path, "request-changes", "AUTHOR", "Other", "issue")
        review.record(self.path, "submit", "Author", "Model", "")
        review.record(self.path, "approve", "author", "Model", "fixed")
        review.check(self.path.read_text(), require_ready=True)
        status, work, text = tasks.read_plan(self.path)
        self.assertIn("OK: T1", tasks.preflight(status, work, "T1", text))
        self.implement()
        self.assertEqual(close.closure_errors(self.path), [])
        approved_digest = review.metadata(self.path.read_text())["digest"]
        dest = close.close(self.path, "builder", "model", "audit")
        self.assertTrue(dest.is_file())
        self.assertEqual(review.metadata(dest.read_text())["status"], "archived")
        self.assertEqual(review.fingerprint(dest.read_text()), approved_digest)
        self.assertIn("**Implementation verified by:** builder (model) |", dest.read_text())
        self.assertIn("archive/fixture.md", Path("specification/plans/README.md").read_text())

    def integrated_fixture(self):
        self.ready()
        self.implement()
        plan_tip = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("switch", "main")
        self.git("commit", "--allow-empty", "-m", "docs: advance main")
        self.git("cherry-pick", plan_tip)
        landed_tip = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("switch", "-c", "session/archive-integrated")
        return plan_tip, landed_tip

    @staticmethod
    def record_integration(plan_tip, landed_tip):
        entry = {"time": NOW, "slug": "fixture", "plan_sha": plan_tip, "main_sha": landed_tip}
        Path(".git/agent-workflow-integrations.log").write_text(json.dumps(entry) + "\n")

    def test_close_verified_post_integration_plan(self):
        plan_tip, landed_tip = self.integrated_fixture()
        self.assertNotEqual(plan_tip, landed_tip)
        self.record_integration(plan_tip, landed_tip)
        self.assertIn("Wrong plan branch", close.closure_errors(self.path))
        pins = (plan_tip, landed_tip)
        self.assertEqual(close.closure_errors(self.path, integrated=pins), [])
        archived = close.close(self.path, "Reviewer", "Model", "integrated audit", integrated=pins)
        self.assertIn(
            f"Recorded integration: {plan_tip} on main as {landed_tip}.", archived.read_text()
        )
        self.assertEqual(review.metadata(archived.read_text())["status"], "archived")
        self.assertEqual(self.git("rev-parse", "plan/fixture").stdout.strip(), plan_tip)
        self.assertEqual(self.git("rev-parse", "main").stdout.strip(), landed_tip)

    def test_integrated_close_refuses_missing_record_or_new_unlanded_work(self):
        plan_tip, landed_tip = self.integrated_fixture()
        self.assertIn(
            "No matching recorded plan integration",
            close.closure_errors(self.path, integrated=(plan_tip, landed_tip)),
        )
        self.git("switch", "plan/fixture")
        Path("unlanded.txt").write_text("extra work\n")
        self.git("add", "unlanded.txt")
        self.git("commit", "-m", "fixture T1: additional unlanded work")
        moved_tip = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("switch", "session/archive-integrated")
        self.record_integration(plan_tip, landed_tip)
        self.assertIn(
            "Integrated closure plan tip has changed",
            close.closure_errors(self.path, integrated=(plan_tip, landed_tip)),
        )
        self.record_integration(moved_tip, landed_tip)
        self.assertIn(
            "Recorded integration does not contain every plan patch",
            close.closure_errors(self.path, integrated=(moved_tip, landed_tip)),
        )

    def enter_pr_lane(self):
        """Commit .github/pr-evidence.json on main and restart plan/fixture there."""
        self.git("switch", "main")
        Path(".github").mkdir()
        Path(".github/pr-evidence.json").write_text(
            '{"version": 1, "required_checks": [], "optional_checks": []}\n'
        )
        self.git("add", ".github/pr-evidence.json")
        self.git("commit", "-m", "docs: activate pull requests")
        self.git("branch", "-f", "plan/fixture", "main")
        self.git("switch", "plan/fixture")

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.argv", ["close_plan", *argv]):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = close.main()
        return code, out.getvalue(), err.getvalue()

    def test_pull_request_lane_refuses_integrated_closure_and_changes_nothing(self):
        self.enter_pr_lane()
        self.ready()
        self.implement()
        head = self.git("rev-parse", "HEAD").stdout.strip()
        pins = ("a" * 40, "b" * 40)
        message = "--integrated is for the private lane"
        for command in ("check", "close"):
            extra = ["--agent", "R", "--model", "M", "--summary", "s"] if command == "close" else []
            code, out, err = self.cli(command, str(self.path), "--integrated", *pins, *extra)
            self.assertEqual(code, 1, err)
            self.assertIn(message, err)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), head)
        self.assertEqual(self.git("status", "--porcelain").stdout.strip(), "")
        self.assertFalse(Path("specification/plans/archive/fixture.md").exists())

    def test_pull_request_lane_closes_on_the_plan_branch_with_its_own_closing_line(self):
        self.enter_pr_lane()
        self.ready()
        self.implement()
        code, out, err = self.cli(
            "close", str(self.path), "--agent", "R", "--model", "M", "--summary", "audit"
        )
        self.assertEqual(code, 0, err)
        self.assertIn("ARCHIVED:", out)
        self.assertIn(
            "Commit fixture closure: audit; land on plan/fixture, then hand the maintainer "
            "plan/fixture at its head to push and open a pull request.",
            out,
        )
        self.assertNotIn("approve integration", out)

    def test_private_lane_closing_line_is_unchanged(self):
        self.ready()
        self.implement()
        code, out, err = self.cli(
            "close", str(self.path), "--agent", "R", "--model", "M", "--summary", "audit"
        )
        self.assertEqual(code, 0, err)
        self.assertIn(
            "Commit fixture closure: audit; ask the maintainer to approve integration.", out
        )

    def test_integrated_close_rejects_product_edits_after_integration(self):
        pins = self.integrated_fixture()
        self.record_integration(*pins)
        Path("unrelated.txt").write_text("out of closure scope\n")
        self.git("add", "unrelated.txt")
        self.git("commit", "-m", "fixture review: include unrelated work")
        self.assertIn(
            "Integrated closure only accepts specification commits above main",
            close.closure_errors(self.path, integrated=pins),
        )

    def test_closure_preserves_stamped_and_historical_plan_links(self):
        for case in ("moving", "neighbor", "historical"):
            with self.subTest(case=case):
                if case != "moving":
                    self.tearDown()
                    self.setUp()
                index = self.path.with_name("README.md")
                protected = self.path
                if case == "moving":
                    self.path.write_text(
                        plan().replace("Goal.", "Goal. See the [index](README.md).")
                    )
                elif case == "neighbor":
                    protected = self.path.with_name("neighbor.md")
                    protected.write_text(plan().replace("Goal.", "Goal. See [owner](fixture.md)."))
                    index.write_text(
                        index.read_text()
                        + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
                    )
                    review.record(protected, "submit", "Author", "Model", "")
                    review.record(protected, "approve", "Reviewer", "Model", "reviewed")
                else:
                    protected = self.path.parent / "archive" / "history.md"
                    protected.parent.mkdir()
                    protected.write_text("# Historical plan\n\nSee [owner](../fixture.md).\n")
                self.prepared()
                before = protected.read_bytes()
                self.assertEqual(close.closure_errors(self.path), [])
                destination = close.close(self.path, "Reviewer", "Model", "audit")
                self.assertTrue(destination.exists())
                if case == "moving":
                    self.assertIn("[index](../README.md)", destination.read_text())
                    self.assertFalse(self.path.exists())
                else:
                    self.assertEqual(protected.read_bytes(), before)
                    self.assertEqual(
                        self.path.read_text(),
                        "<!-- plan-archive-receipt: 1 -->\n\n[Archived plan](archive/fixture.md)\n",
                    )
                    self.assertEqual(validate_plan.validate(self.path)[0], [])
                if case != "historical":
                    review.check((destination if case == "moving" else protected).read_text())

    def test_closure_relinks_survive_the_root_scan(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "scan_root_under_test", WORKFLOW_ROOT / "templates/public-release/scan_root.py"
        )
        scanner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scanner)
        Path("docs").mkdir()
        Path("docs/a.md").write_text("See [the plan](../specification/plans/fixture.md).\n")
        Path("specification/README.md").write_text("See [the plan](plans/fixture.md).\n")
        self.git("add", ".")
        self.git("commit", "-m", "fixture plan: cite the plan")
        self.prepared()
        close.close(self.path, "Reviewer", "Model", "audit")
        self.assertIn("(../specification/plans/archive/fixture.md)", Path("docs/a.md").read_text())
        self.assertIn("(plans/archive/fixture.md)", Path("specification/README.md").read_text())
        found = [
            f for f in scanner.scan_root(Path.cwd()) if f.scan in {"archive-link", "broken-link"}
        ]
        self.assertEqual(found, [])

    def test_all_check_failures_reported(self):
        self.ready()
        text = (
            self.path.read_text()
            .replace("- [x] Complete", "- [ ] Complete")
            .replace("- [x] None", "- [ ] None")
        )
        self.path.write_text(text)
        self.git("add", ".")
        self.git("commit", "-m", "fix stuff")
        self.path.write_text(text + "\nDirty.\n")
        errors = close.closure_errors(self.path)
        joined = "\n".join(errors)
        for expected in (
            "status",
            "Verification and definition of done",
            "Specification changes",
            "dirty",
            "Invalid commit subject",
            "Missing commit for T1",
        ):
            self.assertIn(expected.lower(), joined.lower())

    def test_maintainer_amendment_ready_and_implemented(self):
        self.ready()
        index = self.path.with_name("README.md")
        index.write_text(index.read_text().replace("| ready |", "|  ready  |"))
        self.git("add", "--", str(self.path), "specification/plans/README.md")
        self.git("commit", "-m", "fixture plan: approve")
        before = self.path.read_text()
        index_before = index.read_bytes()
        self.assertIn("NOOP", review.amend(self.path, "Alex", "No change"))
        self.path.write_text(before.replace("Goal.", "Clarified goal."))
        output = io.StringIO()
        with (
            patch(
                "sys.argv",
                [
                    "review_gate",
                    "amend",
                    str(self.path),
                    "--maintainer",
                    "Alex",
                    "--reason",
                    "Clarify wording",
                ],
            ),
            contextlib.redirect_stdout(output),
        ):
            self.assertEqual(review.main(), 0)
        result = output.getvalue()
        self.assertEqual(index.read_bytes(), index_before)
        self.assertIn("-Goal.", result)
        self.assertIn("+Clarified goal.", result)
        amended = self.path.read_text()
        self.assertIn("Maintainer amendment", amended)
        self.assertIn("original reviewer Reviewer (Model)", amended)
        self.assertEqual(review.metadata(before)["verifier"], review.metadata(amended)["verifier"])
        self.assertEqual(review.metadata(before)["verified"], review.metadata(amended)["verified"])
        review.check(amended, require_ready=True)
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture amend: clarify wording")
        audit_code = """import re, subprocess, sys
path = sys.argv[1]
def git(*args):
    return subprocess.check_output(["git", *args], text=True)
before = git("show", "HEAD^:" + path)
after = git("show", "HEAD:" + path)
diff = git("diff", "HEAD^", "HEAD", "--", path)
digest = lambda text: re.search(r"(?m)^\\*\\*Verified hash:\\*\\* (sha256:[0-9a-f]{64})$", text).group(1)
reviewer = re.search(r"(?m)^\\*\\*Verified by:\\*\\* (.+?) \\|", before).group(1)
row = next(line for line in after.splitlines() if "Maintainer amendment" in line)
assert all(value in row for value in ("Alex", "Clarify wording", reviewer, digest(before), digest(after)))
assert "-Goal." in diff and "+Clarified goal." in diff
print("FRESH AMENDMENT AUDIT: committed diff, reviewer, maintainer and hashes match")
"""
        audit = subprocess.run(
            [sys.executable, "-c", audit_code, str(self.path)], capture_output=True, text=True
        )
        self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
        self.assertIn("FRESH AMENDMENT AUDIT", audit.stdout)
        self.implement()
        self.path.write_text(
            self.path.read_text().replace("Clarified goal.", "Further clarified goal.")
        )
        review.amend(self.path, "Alex", "Clarify again")
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture amend: clarify again")
        self.assertEqual(close.commit_errors(self.path), [])

    def test_amendment_link_only_legacy_and_equal_hash_target(self):
        self.path.write_text(plan().replace("Goal.", "Goal. [A](./a.md)."))
        Path("specification/plans/a.md").write_text("# A\n")
        self.ready()
        old = self.path.read_text()
        self.path.write_text(
            review.substitute_metadata(old, digest=review.fingerprint_v2_link_targets(old))
        )
        self.git("add", "--", str(self.path), "specification/plans/README.md")
        self.git("commit", "-m", "fixture plan: approve")
        old_hash = review.metadata(self.path.read_text())["digest"]
        self.path.write_text(self.path.read_text().replace("./a.md", "a.md"))
        result = review.amend(self.path, "Alex", "Correct path spelling")
        self.assertIn("old link targets", result)
        self.assertNotEqual(review.metadata(self.path.read_text())["digest"], old_hash)
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture amend: correct path spelling")
        before = self.path.read_text()
        old_hash = review.metadata(before)["digest"]
        self.path.write_text(before.replace("a.md", "b.md"))
        result = review.amend(self.path, "Alex", "Correct destination")
        self.assertEqual(review.metadata(self.path.read_text())["digest"], old_hash)
        self.assertIn("-a.md", result)
        self.assertIn("+b.md", result)
        self.assertIn("targets a.md to b.md", self.path.read_text())
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture amend: correct destination")
        self.path.write_text(self.path.read_text().replace("[A](b.md)", "[A](b\\|c.md)"))
        review.amend(self.path, "Alex", "Correct target")
        self.assertIn("b&#92;&#124;c.md", self.path.read_text())

    def test_amendment_reference_destination(self):
        self.path.write_text(
            plan().replace(
                "Goal.", "Goal. [Guide][one]\n\n[one]: a.md\n[two]: b.md\n[same]: ./a.md"
            )
        )
        self.ready()
        self.git("add", "--", str(self.path), "specification/plans/README.md")
        self.git("commit", "-m", "fixture plan: approve")
        before = self.path.read_text()
        self.path.write_text(before.replace("[Guide][one]", "[Guide][same]"))
        self.assertIn("NOOP", review.amend(self.path, "Alex", "Same document"))
        self.path.write_text(before.replace("[Guide][one]", "[Guide][two]"))
        self.assertIn("AMENDED", review.amend(self.path, "Alex", "Correct destination"))
        after = self.path.read_text()
        self.assertIn("a.md", after)
        self.assertIn("b.md", after)
        self.assertEqual(review.metadata(before)["digest"], review.metadata(after)["digest"])
        self.assertEqual(review.metadata(before)["verifier"], review.metadata(after)["verifier"])
        collapsed = before.replace("[Guide][one]", "[one][]")
        changed = collapsed.replace("[one][]", "[one][two]")
        self.assertNotEqual(
            review.amendment_targets(collapsed, self.path)[1],
            review.amendment_targets(changed, self.path)[1],
        )

    def test_amendment_cli_reference_with_inline_code_brackets(self):
        self.path.write_text(
            plan().replace(
                "Goal.",
                "Goal. [Guide `routes/[id]`][one]\n\n[one]: a.md\n[two]: b.md\n[same]: ./a.md",
            )
        )
        self.ready()
        self.git("add", "--", str(self.path), "specification/plans/README.md")
        self.git("commit", "-m", "fixture plan: approve")
        before = self.path.read_text()

        def amend():
            return subprocess.run(
                [
                    sys.executable,
                    review.__file__,
                    "amend",
                    str(self.path),
                    "--maintainer",
                    "Alex",
                    "--reason",
                    "Correct destination",
                ],
                capture_output=True,
                text=True,
            )

        self.path.write_text(before.replace("][one]", "][same]"))
        same = self.path.read_bytes()
        noop = amend()
        self.assertEqual(noop.returncode, 0, noop.stdout + noop.stderr)
        self.assertIn("NOOP", noop.stdout)
        self.assertEqual(self.path.read_bytes(), same)
        self.path.write_text(before.replace("][one]", "][two]"))
        result = amend()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("AMENDED", result.stdout)
        after = self.path.read_text()
        row = next(line for line in after.splitlines() if "Maintainer amendment" in line)
        self.assertIn("a.md", row)
        self.assertIn("b.md", row)
        self.assertEqual(review.metadata(before)["digest"], review.metadata(after)["digest"])
        self.assertEqual(review.metadata(before)["verifier"], review.metadata(after)["verifier"])
        review.check(after, require_ready=True)

    def test_amendment_refuses_evidence_metadata_and_unrelated_edits(self):
        self.ready()
        self.git("add", "--", str(self.path), "specification/plans/README.md")
        self.git("commit", "-m", "fixture plan: approve")
        original = self.path.read_text()
        cases = (
            original.replace("**Authors:** Author", "**Authors:** Other"),
            original.replace("- [ ] Done", "- [x] Done"),
            original.replace("- [ ] Done", "- [ ] Changed evidence"),
            original.replace("| Done |", "| Forged |"),
        )
        for text in cases:
            self.path.write_text(text)
            before = self.path.read_bytes()
            with self.assertRaises(ValueError):
                review.amend(self.path, "Alex", "Correct wording")
            self.assertEqual(self.path.read_bytes(), before)
        self.path.write_text(original.replace("Goal.", "Clarified goal."))
        for identity, reason in (
            ("Alex|Other", "reason"),
            ("Alex, Other", "reason"),
            ("Alex (Model)", "reason"),
            ("Alex", "bad\nreason"),
            ("Alex", ""),
        ):
            before = self.path.read_bytes()
            index_before = self.path.with_name("README.md").read_bytes()
            with self.assertRaises(ValueError):
                review.amend(self.path, identity, reason)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(self.path.with_name("README.md").read_bytes(), index_before)
        index = self.path.with_name("README.md")
        saved = index.read_bytes()
        index.write_text(index.read_text().replace("| ready |", "| draft |"))
        with self.assertRaises(ValueError):
            review.amend(self.path, "Alex", "Clarify")
        index.write_bytes(saved)
        self.git("add", "--", str(self.path))
        with self.assertRaisesRegex(ValueError, "clean index"):
            review.amend(self.path, "Alex", "Clarify")

    def test_amendment_resolves_symlinked_paths_before_noop(self):
        other = Path(self.temp.name) / "other" / "nested"
        other.mkdir(parents=True)
        (self.path.parent / "link").symlink_to(other, target_is_directory=True)
        self.path.write_text(plan().replace("Goal.", "Goal. [A](link/../a.md)."))
        (other.parent / "a.md").write_text("# A\n")
        self.ready()
        self.git("add", "--", str(self.path), "specification/plans/README.md")
        self.git("commit", "-m", "fixture plan: approve")
        self.path.write_text(self.path.read_text().replace("link/../a.md", "a.md"))
        result = review.amend(self.path, "Alex", "Correct destination")
        self.assertIn("AMENDED", result)
        self.assertIn("targets link/../a.md to a.md", self.path.read_text())

    def test_amendment_rejects_stale_base_and_unapproved_status(self):
        with self.assertRaisesRegex(ValueError, "ready or implemented"):
            review.amend(self.path, "Alex", "Clarify")
        self.ready()
        self.git("add", "--", str(self.path), "specification/plans/README.md")
        self.git("commit", "-m", "fixture plan: approve")
        self.path.write_text(self.path.read_text().replace("Goal.", "Clarified goal."))
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "different plan blob"):
            review.amend(self.path, "Alex", "Clarify", "main")
        self.assertEqual(self.path.read_bytes(), before)

    def test_protected_fragment_refuses_without_writes(self):
        neighbor = self.path.with_name("neighbor.md")
        neighbor.write_text(plan().replace("Goal.", "Goal. See [owner](fixture.md#section)."))
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        self.prepared()
        before = {path: path.read_bytes() for path in (self.path, neighbor, index)}
        self.assertIn("fragment #section", "\n".join(close.closure_errors(self.path)))
        with self.assertRaisesRegex(ValueError, "fragment #section"):
            close.close(self.path, "Reviewer", "Model", "audit")
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertFalse((self.path.parent / "archive" / self.path.name).exists())

    def test_heading_proof_rejects_ambiguous_prefixes(self):
        target = "## Fixtures\n"
        for prefix in (
            "## `Fixtures`\n",
            "## _Fixtures_\n",
            "## `unmatched\n",
            "  ## Earlier\n",
            "Earlier\n=======\n",
            "> ## Earlier\n",
            "- ## Earlier\n",
            "> - ## Fixtures\n",
            "- > ## Fixtures\n",
            "> Fixtures\n> ===\n",
            "- > Fixtures\n  > ===\n",
            '<a id="fixtures"></a>\n',
            "<a name=fixtures></a>\n",
            "<span id=fixtures></span>\n",
        ):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                close.prove_heading(prefix + target, "fixtures")
        with self.assertRaises(ValueError):
            close.prove_heading("## Fixtures\n## Fixtures\n## Fixtures-1\n", "fixtures-1")
        close.prove_heading("## `other_file.py`\n" + target + "## _later_\n", "fixtures")
        for text in ("```\n## Fixtures\n```\n", "<!-- ## Fixtures -->\n", ""):
            with self.assertRaises(ValueError):
                close.prove_heading(text, "fixtures")

    def test_container_heading_refuses_mixed_closure_without_writes(self):
        self.path.write_text(
            plan().replace("## Scope", "## Valid\n> - ## Fixtures\n## Fixtures\n## Scope")
        )
        neighbor = self.path.with_name("neighbor.md")
        neighbor.write_text(
            plan().replace("Goal.", "Goal. [valid](fixture.md#valid) [bad](fixture.md#fixtures).")
        )
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        self.prepared()
        before = {p: p.read_bytes() for p in (self.path, neighbor, index)}
        with self.assertRaisesRegex(ValueError, "fragment #fixtures"):
            close.close(self.path, "Reviewer", "Model", "audit")
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertFalse((self.path.parent / "archive" / self.path.name).exists())

    def test_multiline_anchor_refuses_without_writes(self):
        for attribute in ('id="fixtures"', "name='fixtures'"):
            with self.subTest(attribute=attribute):
                declaration = f"<a\n {attribute}></a>\n"
                with self.assertRaisesRegex(ValueError, "explicit anchor"):
                    close.prove_heading(declaration + "## Fixtures\n", "fixtures")
                close.prove_heading("<!-- " + declaration + " -->\n## Fixtures\n", "fixtures")
                close.prove_heading("```\n" + declaration + "```\n## Fixtures\n", "fixtures")

        self.path.write_text(plan().replace("## Scope", declaration + "## Fixtures\n## Scope"))
        neighbor = self.path.with_name("neighbor.md")
        neighbor.write_text(plan().replace("Goal.", "Goal. [section](fixture.md#fixtures)."))
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        self.prepared()
        before = {p: p.read_bytes() for p in (self.path, neighbor, index)}
        with self.assertRaisesRegex(ValueError, "fragment #fixtures"):
            close.close(self.path, "Reviewer", "Model", "audit")
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertFalse((self.path.parent / "archive" / self.path.name).exists())

    def test_encoded_anchor_refuses_mixed_closure_without_writes(self):
        declarations = ('<a id="fixt&#117;res"></a>', '<a name="fixt&#x75;res"></a>')
        for declaration in declarations:
            with self.subTest(declaration=declaration):
                with self.assertRaisesRegex(ValueError, "explicit anchor"):
                    close.prove_heading("## Fixtures\n\n" + declaration + "\n", "fixtures")
                close.prove_heading("<!-- " + declaration + " -->\n## Fixtures\n", "fixtures")
                close.prove_heading("```\n" + declaration + "\n```\n## Fixtures\n", "fixtures")
        self.path.write_text(
            plan().replace(
                "## Scope", "## Valid\n## Fixtures\n\n" + "\n".join(declarations) + "\n\n## Scope"
            )
        )
        neighbor = self.path.with_name("neighbor.md")
        neighbor.write_text(
            plan().replace("Goal.", "Goal. [valid](fixture.md#valid) [bad](fixture.md#fixtures).")
        )
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        self.prepared()
        before = {p: p.read_bytes() for p in (self.path, neighbor, index)}
        with self.assertRaisesRegex(ValueError, "fragment #fixtures"):
            close.close(self.path, "Reviewer", "Model", "audit")
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertFalse((self.path.parent / "archive" / self.path.name).exists())

    def test_html_block_heading_refuses_mixed_closure_without_writes(self):
        block = "<div>\n## Fixtures\n</div>\n"
        for opener in ("<div>", "<!DOCTYPE html", "<?processing", "<![CDATA["):
            with self.subTest(opener=opener), self.assertRaises(ValueError):
                close.prove_heading(opener + "\n## Fixtures\n", "fixtures")
        self.path.write_text(plan().replace("## Scope", "## Valid\n" + block + "\n## Scope"))
        neighbor = self.path.with_name("neighbor.md")
        neighbor.write_text(
            plan().replace("Goal.", "Goal. [valid](fixture.md#valid) [bad](fixture.md#fixtures).")
        )
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        self.prepared()
        before = {p: p.read_bytes() for p in (self.path, neighbor, index)}
        with self.assertRaisesRegex(ValueError, "fragment #fixtures"):
            close.close(self.path, "Reviewer", "Model", "audit")
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertFalse((self.path.parent / "archive" / self.path.name).exists())

    def consumer_headings(self):
        return """# Beta test robustness, E2E hardening and advisory quality checks
## Goal
## Scope
## Required reading
## Codebase context
## Technical decisions
### Interfaces and behaviour
#### 1. `tests/helpers/advisory-a11y.ts`
#### 2. `tests/helpers/e2e-settlement.ts`
#### 3. Playwright & `package.json` tier selection
#### 4. `.github/workflows/ci.yml` job graph
### Content fixtures and Markdown validation
```
## Fixtures
```
## Specification changes
## Implementation tasks
### T1 — Add shared advisory-a11y and E2E settlement helpers and Storybook beta a11y toggle
### T2 — Route inline `AxeBuilder` checks in mixed functional E2E suites through `runAdvisoryAxe`
### T3 — Harden brittle, hardcoded, and known-failing functional E2E tests
### T4 — Separate blocking and advisory E2E tiers, empty `KNOWN_FAILURES`, register commands in `AGENTS.md`, and update CI workflow
### T5 — Sync specifications and `specification/HUMAN.md`
### T6 — Share Markdown validation across development, staged commits and CI
## _unrelated later formatting_
"""

    def test_consumer_heading_sequence(self):
        text = self.consumer_headings()
        for fragment in (
            "content-fixtures-and-markdown-validation",
            "t6--share-markdown-validation-across-development-staged-commits-and-ci",
        ):
            close.prove_heading(text, fragment)

    def test_neutral_section_projection_preserves_other_bytes(self):
        self.path.write_text(plan().replace("## Scope", "## Fixtures\nDetails.\n## Scope"))
        neighbor = self.path.with_name("neighbor.md")
        neighbor.write_text(
            plan().replace(
                "Goal.", 'Goal. [section](fixture.md#fixtures "Title") and [whole](fixture.md).'
            )
        )
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        self.prepared()
        before = neighbor.read_text()
        self.assertEqual(close.closure_errors(self.path), [])
        self.assertEqual(neighbor.read_text(), before)
        close.close(self.path, "Closer", "Model", "audit")
        self.assertEqual(
            neighbor.read_text(),
            before.replace("fixture.md#fixtures", "archive/fixture.md#fixtures"),
        )
        review.check(neighbor.read_text(), require_ready=True)
        self.assertIn("plan-archive-receipt", self.path.read_text())

    def test_mixed_section_projection_and_dirty_source_refuse(self):
        self.path.write_text(plan().replace("## Scope", "## Fixtures\nDetails.\n## Scope"))
        neighbor = self.path.with_name("neighbor.md")
        neighbor.write_text(
            plan().replace(
                "Goal.", "Goal. [valid](fixture.md#fixtures) [missing](fixture.md#missing)."
            )
        )
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        self.prepared()
        before = {p: p.read_bytes() for p in (self.path, neighbor, index)}
        with self.assertRaisesRegex(ValueError, "fragment #missing"):
            close.archive_changes(Path.cwd(), self.path, self.path.read_text())
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        neighbor.write_text(neighbor.read_text().replace("#missing", "#fixtures"))
        with self.assertRaisesRegex(ValueError, "fragment #fixtures"):
            close.archive_changes(Path.cwd(), self.path, self.path.read_text())
        self.assertFalse((self.path.parent / "archive" / self.path.name).exists())

    def test_implemented_neutral_section_source(self):
        self.path.write_text(plan().replace("## Scope", "## Fixtures\nDetails.\n## Scope"))
        neighbor = self.path.with_name("neighbor.md")
        neighbor.write_text(plan().replace("Goal.", "Goal. [section](fixture.md#fixtures)."))
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        neighbor.write_text(review.substitute_metadata(neighbor.read_text(), status="implemented"))
        index.write_text(
            index.read_text().replace(
                "| [neighbor](neighbor.md) | ready |", "| [neighbor](neighbor.md) | implemented |"
            )
        )
        self.prepared()
        before = neighbor.read_text()
        close.close(self.path, "Closer", "Model", "audit")
        self.assertEqual(
            neighbor.read_text(),
            before.replace("fixture.md#fixtures", "archive/fixture.md#fixtures"),
        )
        review.check(neighbor.read_text(), require_ready=True)

    def test_old_stamped_model_beta_chart_projection(self):
        plans = self.path.parent
        model = plans / "model-training-workflow.md"
        self.path.rename(model)
        self.path = model
        index = plans / "README.md"
        index.write_text(index.read_text().replace("fixture.md", model.name))
        chart = plans / "chart.md"
        chart.write_text(plan().replace("Goal.", "Goal. [Model](model-training-workflow.md)."))
        dot = plans / "workflow-next-step-dot.md"
        dot.write_text(plan())
        index.write_text(
            index.read_text()
            + "| [chart](chart.md) | draft | Author (Model) | — | chart |\n| [dot](workflow-next-step-dot.md) | draft | Author (Model) | — | dot |\n"
        )
        review.record(chart, "submit", "Author", "Model", "")
        review.record(chart, "approve", "Reviewer", "Model", "reviewed")
        chart.write_text(
            review.substitute_metadata(
                chart.read_text(), digest=review.fingerprint_v2_link_targets(chart.read_text())
            )
        )
        archive = plans / "archive"
        archive.mkdir()
        beta = archive / "beta-console-errors-and-csp-fixes.md"
        beta_text = chart.read_text().replace(
            "[Model](model-training-workflow.md)", "[Model](../model-training-workflow.md)"
        )
        beta_text = review.substitute_metadata(beta_text, status="archived")
        beta.write_text(
            beta_text.replace(
                "**Implementation verified by:** — | **Implementation verified:** —",
                f"**Implementation verified by:** Closer (Model) | **Implementation verified:** {NOW}",
            )
        )
        index.write_text(
            index.read_text()
            + "| [beta](archive/beta-console-errors-and-csp-fixes.md) | archived | Author (Model) | Reviewer (Model) | beta |\n"
        )
        model.write_text(
            plan().replace(
                "Goal.",
                "Goal. [Beta](archive/beta-console-errors-and-csp-fixes.md) and [Dot](workflow-next-step-dot.md).",
            )
        )
        headings = self.consumer_headings().splitlines()
        model_text = model.read_text().replace("# Fixture plan", headings[0], 1)
        model_text = model_text.replace(
            "## Codebase context", "## Required reading\n\n## Codebase context", 1
        )
        model_text = model_text.replace(
            "Decision.\n## Specification changes",
            "Decision.\n"
            + "\n".join(headings[6:12])
            + "\n```\n## Fixtures\n```\n## Specification changes",
            1,
        )
        model_text = model_text.replace("### T1 — Implement", headings[17], 1)
        additional = []
        for heading in headings[18:23]:
            additional.append(
                heading
                + "\n- **Depends on:** None\n- **Risk:** routine\n- **Likely files:** `a`\n- **Must not touch:** None\n- **Implementation:** Work.\n- **Acceptance criteria:**\n  - [x] Done\n- **Verification:** Check.\n- **Progress:** [x] Complete\n"
            )
        model_text = model_text.replace(
            "## Verification and definition of done",
            "".join(additional)
            + "## _unrelated later formatting_\n## Verification and definition of done",
            1,
        )
        model.write_text(model_text)
        help_plan = plans / "help.md"
        fragments = (
            "content-fixtures-and-markdown-validation",
            "t6--share-markdown-validation-across-development-staged-commits-and-ci",
        )
        help_plan.write_text(
            plan().replace(
                "Goal.",
                f'Goal. [fixtures](model-training-workflow.md#{fragments[0]} "Title") and [T6](model-training-workflow.md#{fragments[1]}).',
            )
        )
        index.write_text(
            index.read_text() + "| [help](help.md) | draft | Author (Model) | — | help |\n"
        )
        review.record(help_plan, "submit", "Author", "Model", "")
        review.record(help_plan, "approve", "Reviewer", "Model", "reviewed")
        self.ready()
        model.write_text(
            review.substitute_metadata(
                model.read_text(), digest=review.fingerprint_v2_link_targets(model.read_text())
            )
        )
        text = (
            model.read_text()
            .replace("- [ ] Done", "- [x] Done")
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
        )
        model.write_text(text)
        with patch(
            "sys.argv",
            [
                "task_gate",
                str(model),
                "--mark-implemented",
                "--agent",
                "Builder",
                "--model",
                "Model",
            ],
        ):
            self.assertEqual(tasks.main(), 0)
        source = WORKFLOW_ROOT
        installation = tempfile.TemporaryDirectory(prefix="staged-workflow-skills-")
        self.addCleanup(installation.cleanup)
        staged = Path(installation.name) / "skills"
        shutil.copytree(TESTED_SKILLS, staged, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(source / ".githooks", ".githooks")
        shutil.copyfile(source / "dprint.json", "dprint.json")
        with Path(".gitignore").open("a") as ignore:
            ignore.write("__pycache__/\n/node_modules/\n")
        package = json.loads((source / "package.json").read_text())
        scripts = {
            "plans:close": "verify-implementation/scripts/close_plan.py",
            "plans:check": "create-plan/scripts/validate_plan.py",
            "plans:review": "verify-plan/scripts/review_gate.py",
        }
        for name, relative in scripts.items():
            package["scripts"][name] = f"python3 {shlex.quote(str(staged / relative))}"
        Path("package.json").write_text(json.dumps(package, indent=2) + "\n")
        identities = {
            name: {
                "path": str((staged / relative).resolve()),
                "sha256": hashlib.sha256((staged / relative).read_bytes()).hexdigest(),
            }
            for name, relative in scripts.items()
        }
        revision = subprocess.check_output(
            ["git", "-C", str(source), "rev-parse", "HEAD"], text=True
        ).strip()
        print(
            f"INSTALLED WRAPPER FIXTURE: workflow_revision={revision}; source={TESTED_SKILLS}; staged={staged}; scripts={identities}"
        )
        Path("node_modules").symlink_to(primary_node_modules(source), target_is_directory=True)
        formatted = subprocess.run(
            [
                "node_modules/.bin/prettier",
                "--write",
                "--ignore-path",
                ".gitignore",
                "--",
                str(model),
                str(chart),
                str(beta),
                str(dot),
                str(index),
                str(help_plan),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(formatted.returncode, 0, formatted.stdout + formatted.stderr)
        self.git("switch", "-c", "session/model")
        self.git("branch", "plan/model-training-workflow")
        self.git("add", ".")
        self.git("commit", "-m", "model-training-workflow T1: implement")
        for number in range(2, 7):
            self.git(
                "commit", "--allow-empty", "-m", f"model-training-workflow T{number}: implement"
            )
        original = {path: path.read_bytes() for path in (model, beta, chart, index, help_plan)}
        stamp = review.metadata(model.read_text())["digest"]
        check = subprocess.run(
            ["bun", "run", "plans:close", "check", str(model)], capture_output=True, text=True
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn(str(staged / scripts["plans:close"]), check.stdout + check.stderr)
        self.assertEqual({path: path.read_bytes() for path in original}, original)
        replace = plan_operations.replace

        def fail_index(path, expected, contents):
            if path == index.absolute():
                raise OSError("injected index failure")
            return replace(path, expected, contents)

        with patch.object(plan_operations, "replace", side_effect=fail_index):
            with self.assertRaisesRegex(OSError, "injected index failure"):
                close.close(model, "Closer", "Model", "audit")
        self.assertEqual({path: path.read_bytes() for path in original}, original)
        self.assertFalse((archive / model.name).exists())
        self.assertIsNone(plan_operations.unfinished(Path.cwd()))
        result = subprocess.run(
            [
                "bun",
                "run",
                "plans:close",
                "close",
                str(model),
                "--agent",
                "Closer",
                "--model",
                "Model",
                "--summary",
                "audit",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(staged / scripts["plans:close"]), result.stdout + result.stderr)
        destination = archive / model.name
        self.assertIn("[Beta](beta-console-errors-and-csp-fixes.md)", destination.read_text())
        self.assertIn("[Dot](../workflow-next-step-dot.md)", destination.read_text())
        self.assertEqual(review.metadata(destination.read_text())["digest"], stamp)
        self.assertEqual(beta.read_bytes(), original[beta])
        self.assertEqual(chart.read_bytes(), original[chart])
        expected_help = (
            original[help_plan]
            .decode()
            .replace("model-training-workflow.md#", "archive/model-training-workflow.md#")
        )
        self.assertEqual(help_plan.read_text(), expected_help)
        self.assertEqual(validate_plan.validate(model)[0], [])
        self.assertEqual(validate_plan.validate(destination)[0], [])
        records.validate_owners([model.stem], Path.cwd(), allow_empty=False)
        review.check(chart.read_text(), require_ready=True)
        for name, arguments in (
            ("plans:check", []),
            ("plans:review", ["check", str(chart), "--require-ready"]),
            ("plans:review", ["check", str(help_plan), "--require-ready"]),
        ):
            checked = subprocess.run(
                ["bun", "run", name, *arguments], capture_output=True, text=True
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn(str(staged / scripts[name]), checked.stdout + checked.stderr)
        with patch("sys.argv", ["validate_plan"]):
            self.assertEqual(validate_plan.main(), 0)
        before_hook_bytes = destination.read_bytes()
        before_hook = review.sections(before_hook_bytes.decode("utf-8"))
        self.git("config", "core.hooksPath", ".githooks")
        self.assertEqual(self.git("config", "core.hooksPath").stdout.strip(), ".githooks")
        self.git("add", "--", str(model), str(destination), str(index), str(help_plan))
        with tempfile.TemporaryDirectory(prefix="closure-dprint-") as stub_dir:
            stub = Path(stub_dir) / "dprint"
            marker = Path(stub_dir) / "called"
            stub.write_text(
                f"#!{sys.executable}\nfrom pathlib import Path\nPath({str(marker)!r}).write_text('called')\n"
            )
            stub.chmod(0o755)
            with patch.dict(os.environ, {"PATH": stub_dir + os.pathsep + os.environ["PATH"]}):
                self.git("commit", "-m", "model-training-workflow closure: archive")
            self.assertEqual(marker.read_text(), "called")
        receipt_blob = self.git("show", f"HEAD:{model}").stdout
        archive_blob = self.git("show", f"HEAD:{destination}").stdout
        self.assertEqual(self.git("show", f"HEAD:{help_plan}").stdout, expected_help)
        parent_help = self.git("show", f"HEAD^:{help_plan}").stdout
        parent_target = self.git("show", f"HEAD^:{model}").stdout
        self.assertEqual(parent_help.encode(), original[help_plan])
        for fragment in fragments:
            self.assertIn(f"model-training-workflow.md#{fragment}", parent_help)
            self.assertIn(f"archive/model-training-workflow.md#{fragment}", expected_help)
            close.prove_heading(parent_target, fragment)
            close.prove_heading(archive_blob, fragment)
        self.assertEqual(
            close.heading_candidates(parent_target), close.heading_candidates(archive_blob)
        )
        self.assertNotEqual(
            expected_help,
            parent_help.replace("model-training-workflow.md#", "archive/unrelated.md#"),
        )
        self.assertEqual(
            receipt_blob,
            "<!-- plan-archive-receipt: 1 -->\n\n[Archived plan](archive/model-training-workflow.md)\n",
        )
        self.assertEqual(archive_blob.encode(), destination.read_bytes())
        self.assertEqual(archive_blob.encode(), before_hook_bytes)
        after_hook = review.sections(archive_blob)
        for section in (*review.NORMATIVE, "Required reading", "Specification changes"):
            self.assertEqual(after_hook.get(section), before_hook.get(section))
        # Trace review-codebase's documented inventory separately from CLI checks.
        _, rows, _ = plan_index.parse(index.read_text())
        direct = list(plans.glob("*.md"))
        candidates = list(archive.glob("*.md")) + [p for p in direct if p.name != "README.md"]
        receipt_target = plan_index.worktree_receipt(model, model.read_bytes().decode())
        overlap = {receipt_target if p == model else p for p in candidates}
        self.assertEqual(sum(p == destination for p in overlap), 1)
        self.assertIn(model, candidates)
        self.assertIn(destination, candidates)
        self.assertEqual(rows[model.name].link[2], f"archive/{model.name}")
        malformed = plans / "malformed.md"
        malformed.write_text("<!-- plan-archive-receipt: broken -->\n")
        unindexed = plans / "unindexed.md"
        unindexed.write_text(plan())
        self.assertTrue(validate_plan.validate(malformed)[0])
        self.assertTrue(validate_plan.validate(unindexed)[0])
        self.assertIn(malformed, list(plans.glob("*.md")))
        self.assertIn(unindexed, list(plans.glob("*.md")))
        print(
            "REVIEW-CODEBASE INVENTORY: one Model overlap; former and canonical paths reserved; malformed and unindexed paths retained"
        )

    def test_projection_preserves_self_fragment_title_and_outside_target(self):
        support = self.path.with_name("support.txt")
        support.write_text("support\n")
        outside = "../../../../unavailable-closure-fixture.md"
        self.path.write_text(
            plan().replace(
                "Goal.",
                f'Goal. [self](fixture.md#part "Self") [support](support.txt#part "Title") [outside]({outside}).',
            )
        )
        self.prepared()
        before_target = (self.path.parent / outside).resolve()
        stale = self.path.read_text().replace("support.txt#part", "fixture.md#part")
        with self.assertRaisesRegex(ValueError, "protected plan wording"):
            close.archive_changes(Path.cwd(), self.path, stale)
        self.assertEqual(close.closure_errors(self.path), [])
        destination = close.close(self.path, "Closer", "Model", "audit")
        text = destination.read_text()
        self.assertIn('[self](fixture.md#part "Self")', text)
        self.assertIn('[support](../support.txt#part "Title")', text)
        self.assertIn(f"[outside]({os.path.relpath(before_target, destination.parent)}).", text)

    def test_zero_commits_and_wrong_branch(self):
        self.git("switch", "main")
        result = "\n".join(close.closure_errors(self.path))
        self.assertIn("Wrong plan branch", result)
        self.assertIn("No commits since base", result)

    def test_links_inside_code_are_left_alone(self):
        text = "x [a](missing.md) `[b](./b.md)` and\n```\nISO ^(?:[T ](\\d{2}))$\n```\n[c](fixture.md) [`d.md`](d.md)\n"
        seen = []
        result = close.sub_links(lambda m: seen.append(m.group(2)) or m.group(0), text)
        self.assertEqual(result, text)
        self.assertEqual(seen, ["missing.md", "fixture.md", "d.md"])

    def test_close_archives_attested_request_with_reconciled_residual(self):
        self.ready()
        self.implement()
        request = Path("specification/requests/2026-01-01-fixture.md")
        request.parent.mkdir()
        body = (
            "# Request\n\n**Status:** planned\n**Upstream plan:** [Fixture](../plans/fixture.md)\n\n"
            "## Capability needed\n\nDeferred fixture capability.\n\n"
        )
        inventory = {
            "schema": 1,
            "owners": ["fixture"],
            "items": [
                {
                    "item": "Q1",
                    "passage": "Deferred fixture capability.",
                    "state": "deferred",
                    "reason": "Outside delivery",
                    "key": "fixture-capability",
                    "source": "workflow:request/2026-01-01-fixture#Q1",
                },
            ],
        }
        body_hash, items_hash = records.attestation_digests(body, inventory)
        inventory["attestation"] = {
            "complete": True,
            "reviewer": "Reviewer (Model)",
            "utc": "2026-11-25T10:00:00Z",
            "body_sha256": body_hash,
            "inventory_sha256": items_hash,
        }
        request.write_text(
            body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n"
        )
        self.git("add", "--", str(request))
        self.git("commit", "-m", "fixture review: attest request accounting")
        self.assertEqual(close.closure_errors(self.path), [])
        archive = close.close(self.path, "Reviewer", "Model", "verified work")
        self.assertTrue(archive.is_file())
        self.assertEqual(
            records.parse_receipt(request, request.read_text())["location"], "archived"
        )
        self.assertIn("fixture-capability", Path("specification/plans/BACKLOG.md").read_text())

    def test_close_v2_mixed_withdrawal(self):
        self.ready()
        self.implement()
        commit = self.git("rev-parse", "HEAD").stdout.strip()
        Path("package.json").write_text('{"name":"fixture"}')
        citation = f"fixture@{commit}:specification/plans/fixture.md#decision"
        request = Path("specification/requests/2026-01-01-fixture.md")
        receipt = request.parent / "receipts" / request.name
        receipt.parent.mkdir(parents=True)
        (request.parent / "README.md").write_text(
            "# Requests\n\n<!-- request-intake-format: 2 -->\n"
        )
        session = "refs/heads/session/receiver"
        body = (
            "# Request\n<!-- request-body-format: 2 -->\n\n**Status:** planned\n"
            f"**Upstream plan:** [Fixture](../plans/fixture.md)\n**Decision session:** `{session}`\n\n"
            "## Capability needed\n\n- **Q1:** Delivered.\n- **Q2:** Deferred.\n- **Q3:** Withdrawn.\n\n"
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
                },
                {
                    "item": "Q2",
                    "passage": "Deferred.",
                    "state": "deferred",
                    "reason": "Later",
                    "key": "fixture-deferred",
                    "source": "workflow:request/2026-01-01-fixture#Q2",
                },
                {
                    "item": "Q3",
                    "passage": "Withdrawn.",
                    "state": "withdrawn",
                    "reason": "Requester withdrew",
                    "evidence": [citation],
                },
            ],
        }
        body_hash, items_hash = records.attestation_digests(body, inventory)
        inventory["attestation"] = {
            "complete": True,
            "reviewer": "Reviewer (Model)",
            "utc": NOW,
            "body_sha256": body_hash,
            "inventory_sha256": items_hash,
        }
        request.write_text(
            body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n"
        )
        receipt.write_bytes(records.receipt(receipt, request, "planned", session, "active"))
        self.git(
            "add",
            "--",
            "package.json",
            str(request),
            str(receipt),
            str(request.parent / "README.md"),
        )
        self.git("commit", "-m", "fixture review: attest mixed request")
        self.assertEqual(close.closure_errors(self.path), [])
        close.close(self.path, "Reviewer", "Model", "verified work")
        archived = request.parent / "archive" / request.name
        self.assertIn(citation, archived.read_text())
        self.assertIn("- **Q3:** Withdrawn.", archived.read_text())
        retained = records.parse_receipt(receipt, receipt.read_text())
        self.assertEqual(
            (retained["decision"], retained["decision_session"], retained["location"]),
            ("planned", session, "archived"),
        )
        self.assertIn("fixture-deferred", Path("specification/plans/BACKLOG.md").read_text())

    def test_close_keeps_request_link_and_archived_plan_row_in_shared_index(self):
        self.prepared()
        source = Path(__file__).resolve().parents[3]
        shutil.copytree(source / "global-skills", "global-skills")
        shutil.copyfile(source / "package.json", "package.json")
        Path(".gitignore").write_text("/.agent-workflow/\n/global-skills/\n/package.json\n")
        request = Path("specification/requests/2026-01-01-fixture.md")
        receipt = request.parent / "receipts" / request.name
        receipt.parent.mkdir(parents=True)
        (request.parent / "README.md").write_text(
            "# Requests\n\n<!-- request-intake-format: 2 -->\n"
        )
        session = "refs/heads/session/receiver"
        body = (
            "# Request\n<!-- request-body-format: 2 -->\n\n**Status:** planned\n"
            f"**Upstream plan:** [Fixture](../plans/fixture.md)\n**Decision session:** `{session}`\n\n"
            "## Capability needed\n\n- **Q1:** Capability.\n\n"
        )
        inventory = {
            "schema": 1,
            "owners": ["fixture"],
            "items": [
                {
                    "item": "Q1",
                    "passage": "Capability.",
                    "state": "delivered",
                    "evidence": [".gitignore"],
                },
            ],
        }
        body_hash, items_hash = records.attestation_digests(body, inventory)
        inventory["attestation"] = {
            "complete": True,
            "reviewer": "Reviewer (Model)",
            "utc": NOW,
            "body_sha256": body_hash,
            "inventory_sha256": items_hash,
        }
        request.write_text(
            body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n"
        )
        receipt.write_bytes(records.receipt(receipt, request, "planned", session, "active"))
        index = self.path.with_name("README.md")
        index.write_text(
            index.read_text().replace("| fixture |", f"| [source](../requests/{request.name}) |")
        )
        self.path.write_text(
            self.path.read_text().replace(
                "| Done |",
                f'| ``[```]`` [source\nlabel](../requests/{request.name}#detail "Title") `done` and [archive](../requests/archive/{request.name}#detail "Title") and `[` [source\nlabel](../requests/{request.name}) and \\` [escaped](../requests/{request.name}#detail "Title") and ```code``` [triple](../requests/{request.name}#detail "Title") and [label `]`](../requests/{request.name}#detail "Title") |',
            )
        )
        examples = f"unmatched [\n\n`[hidden](../requests/{request.name})`\n\n    [hidden](../requests/{request.name})\n\n> ~~~\n> [hidden](../requests/{request.name})\n> ~~~\n\n\\[hidden](../requests/{request.name})\n"
        examples += f"- ~~~\n  > [hidden](../requests/{request.name})\n  ~~~\n\n"
        examples += f"-     [hidden](../requests/{request.name})\n\n- ~~~\n  - [hidden](../requests/{request.name})\n  ~~~\n\n"
        examples += f"Heading\n===\n    [hidden](../requests/{request.name})\n\nordinary\n***\n    [hidden](../requests/{request.name})\n\n"
        examples += f"# Heading\n    [hidden](../requests/{request.name})\n\nparagraph\n>     [hidden](../requests/{request.name})\n"
        controls = f"unmatched [\n\n[real](../requests/{request.name})\n\nordinary paragraph\n    [continuation](../requests/{request.name})\n"
        controls += f'\n- ~~~\n  > [hidden](../requests/{request.name})\n  ~~~\n\n[after](../requests/{request.name}#detail "Title")\n'
        controls += f'\n- item\n\n    [list](../requests/{request.name}#detail "Title")\n'
        quote_controls = f'unmatched `\n> [quote](../requests/{request.name}#detail "Title") `done`\n> unmatched `\n>\n> [next](../requests/{request.name}#detail "Title") `done`\n'
        boundary_controls = (
            f'- ~~~\n- [sibling](../requests/{request.name}#detail "Title") `done`\n\n'
        )
        boundary_controls += f'unfinished `\n---\n[setext](../requests/{request.name}#detail "Title") `done`\n\nunfinished `\n***\n[thematic](../requests/{request.name}#detail "Title") `done`\n'
        self.path.write_text(
            self.path.read_text().replace(
                "## Plan review history",
                boundary_controls
                + "\n"
                + examples
                + "\n"
                + controls
                + "\n"
                + quote_controls
                + "\n## Plan review history",
            )
        )
        other = request.parent / "2026-01-02-open.md"
        other.write_text(
            f'# Open\n\n**Status:** open\n\n``[```]`` [source\nlabel]({request.name}#detail "Snapshot") `done`\n'
        )
        self.git("add", "--", "specification")
        self.git("commit", "-m", "fixture review: add indexed v2 request")

        for prefix in (r"\` ", "```code``` ", ""):
            label = "source `]`" if not prefix else "source"
            other.write_text(
                f'# Open\n\n**Status:** open\n\n{prefix}[{label}]({request.name}#detail "Snapshot")\n'
            )
            before_case = {p: p.read_bytes() for p in (self.path, index, request, receipt, other)}
            for args in (
                ("check",),
                ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
            ):
                result = subprocess.run(
                    ["bun", "run", "plans:close", args[0], str(self.path), *args[1:]],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(other.name, result.stderr)
                self.assertIn(request.name, result.stderr)
                self.assertEqual({p: p.read_bytes() for p in before_case}, before_case)
        other.write_text(
            f'# Open\n\n**Status:** open\n\n``[```]`` [source\nlabel]({request.name}#detail "Snapshot") `done`\n'
        )
        before = {p: p.read_bytes() for p in (self.path, index, request, receipt, other)}
        self.assertIn("protected citation", "\n".join(close.closure_errors(self.path)))
        with self.assertRaisesRegex(ValueError, "protected citation"):
            close.close(self.path, "Reviewer", "Model", "audit")
        for args in (
            ("check",),
            ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
        ):
            result = subprocess.run(
                ["bun", "run", "plans:close", args[0], str(self.path), *args[1:]],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("protected citation", result.stderr)
            self.assertIn(other.name, result.stderr)
            self.assertIn(request.name, result.stderr)
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertFalse((request.parent / "archive" / request.name).exists())
        other.write_text(
            f'# Open\n\n**Status:** open\n\n- ~~~\n  > [example]({request.name})\n  ~~~\n\n[real]({request.name}#detail "Title")\n'
        )
        before_case = {p: p.read_bytes() for p in (self.path, index, request, receipt, other)}
        for args in (
            ("check",),
            ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
        ):
            result = subprocess.run(
                ["bun", "run", "plans:close", args[0], str(self.path), *args[1:]],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(other.name, result.stderr)
            self.assertIn(request.name, result.stderr)
            self.assertEqual({p: p.read_bytes() for p in before_case}, before_case)
            self.assertFalse((request.parent / "archive" / request.name).exists())
        for prefix in (
            "unmatched `\n> ",
            "> unmatched `\n>\n> ",
            "unfinished `\n---\n",
            "unfinished `\n***\n",
            "unfinished `\n* * *\n",
            "unfinished `\n- - -\n",
            "- ~~~\n- ",
        ):
            other.write_text(
                f'# Open\n\n**Status:** open\n\n{prefix}[source]({request.name}#detail "Snapshot") `done`\n'
            )
            before_case = {p: p.read_bytes() for p in (self.path, index, request, receipt, other)}
            for args in (
                ("check",),
                ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
            ):
                result = subprocess.run(
                    ["bun", "run", "plans:close", args[0], str(self.path), *args[1:]],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(other.name, result.stderr)
                self.assertIn(request.name, result.stderr)
                self.assertEqual({p: p.read_bytes() for p in before_case}, before_case)
        other.write_text(
            f'# Open\n\n**Status:** open\n\n- item\n\n    [list]({request.name}#detail "Snapshot")\n'
        )
        before_case = {p: p.read_bytes() for p in (self.path, index, request, receipt, other)}
        for args in (
            ("check",),
            ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
        ):
            result = subprocess.run(
                ["bun", "run", "plans:close", args[0], str(self.path), *args[1:]],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(other.name, result.stderr)
            self.assertIn(request.name, result.stderr)
            self.assertEqual({p: p.read_bytes() for p in before_case}, before_case)
        for prefix in ("unmatched [\n\n", "ordinary paragraph\n    "):
            other.write_text(f"# Open\n\n**Status:** open\n\n{prefix}[source]({request.name})\n")
            before_case = {p: p.read_bytes() for p in (self.path, index, request, receipt, other)}
            for args in (
                ("check",),
                ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
            ):
                result = subprocess.run(
                    ["bun", "run", "plans:close", args[0], str(self.path), *args[1:]],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(other.name, result.stderr)
                self.assertIn(request.name, result.stderr)
                self.assertEqual({p: p.read_bytes() for p in before_case}, before_case)
        protected_examples = examples.replace("../requests/", "")
        other.write_text(
            f"# Open\n\n**Status:** open\n\n[source](receipts/{request.name})\n\n"
            + protected_examples
        )
        self.git("add", "--", str(other), ".gitignore")
        self.git("commit", "-m", "fixture review: repair open citation")
        preimage = self.path.read_text()
        cited = preimage.replace("Goal.", f"Goal. [source](../requests/{request.name}).")
        self.path.write_text(review.substitute_metadata(cited, digest=review.fingerprint(cited)))
        for command in (
            ("check",),
            ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
        ):
            snapshots = {p: p.read_bytes() for p in (self.path, request, receipt, index, other)}
            result = subprocess.run(
                ["bun", "run", "plans:close", command[0], str(self.path), *command[1:]],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("stamped links", result.stderr)
            self.assertEqual({p: p.read_bytes() for p in snapshots}, snapshots)
        self.path.write_text(preimage)
        self.assertEqual(close.closure_errors(self.path), [])
        fingerprint = review.metadata(self.path.read_text())["digest"]
        result = subprocess.run(
            ["bun", "run", "plans:close", "check", str(self.path)], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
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
                "audit",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = self.path.parent / "archive" / self.path.name
        self.assertEqual(validate_plan.validate(archive), ([], []))
        self.assertEqual(review.fingerprint(archive.read_text()), fingerprint)
        self.assertEqual(
            archive.read_text().count(f'../../requests/archive/{request.name}#detail "Title"'), 12
        )
        self.assertIn("``[```]`` [source\nlabel]", archive.read_text())
        self.assertIn(
            f'[list](../../requests/archive/{request.name}#detail "Title")', archive.read_text()
        )
        self.assertIn(
            f"- ~~~\n  > [hidden](../requests/{request.name})\n  ~~~", archive.read_text()
        )
        self.assertIn(
            f'[after](../../requests/archive/{request.name}#detail "Title")', archive.read_text()
        )
        self.assertIn(
            boundary_controls.replace("../requests/", "../../requests/archive/"),
            archive.read_text(),
        )
        self.assertIn(
            quote_controls.replace("../requests/", "../../requests/archive/"), archive.read_text()
        )
        self.assertIn(examples, archive.read_text())
        self.assertIn(protected_examples, other.read_text())
        self.assertIn(f"[real](../../requests/receipts/{request.name})", archive.read_text())
        self.assertIn(
            f"[continuation](../../requests/receipts/{request.name})", archive.read_text()
        )
        self.assertIn("`done`", archive.read_text())
        self.assertIn("`[` [source\nlabel]", archive.read_text())
        self.assertTrue((request.parent / "archive" / request.name).is_file())
        self.assertIn(f"[source](../requests/receipts/{request.name})", index.read_text())
        self.assertFalse(request.exists())
        self.assertEqual(
            records.parse_receipt(receipt, receipt.read_text())["location"], "archived"
        )

    def test_surviving_attested_request_requires_current_digest(self):
        self.prepared()
        source = Path(__file__).resolve().parents[3]
        shutil.copytree(source / "global-skills", "global-skills")
        shutil.copyfile(source / "package.json", "package.json")
        Path(".gitignore").write_text("/.agent-workflow/\n/global-skills/\n/package.json\n")
        other = self.path.with_name("other.md")
        other.write_text(plan())
        request = Path("specification/requests/2026-01-01-fixture.md")
        request.parent.mkdir()
        body = (
            "# Request\n\n**Status:** planned\n**Upstream plan:** "
            "[Fixture](../plans/fixture.md) and [Other](../plans/other.md)\n\n"
            "## Capability needed\n\n- **Q1:** Capability.\n\n"
        )
        inventory = {
            "schema": 1,
            "owners": ["fixture", "other"],
            "items": [
                {
                    "item": "Q1",
                    "passage": "Capability.",
                    "state": "delivered",
                    "evidence": [".gitignore"],
                },
            ],
        }
        body_hash, items_hash = records.attestation_digests(body, inventory)
        inventory["attestation"] = {
            "complete": True,
            "reviewer": "Reviewer (Model)",
            "utc": NOW,
            "body_sha256": body_hash,
            "inventory_sha256": items_hash,
        }
        valid = body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n"
        stale = valid.replace("# Request", "# Request edited", 1)
        request.write_text(stale)
        self.git("add", "--", "specification", ".gitignore")
        self.git("commit", "-m", "fixture review: stale request")
        before = {p: p.read_bytes() for p in (self.path, request, other)}
        for args in (
            ("check",),
            ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
        ):
            result = subprocess.run(
                ["bun", "run", "plans:close", args[0], str(self.path), *args[1:]],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(request.name, result.stderr)
            self.assertIn("attestation", result.stderr)
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        request.write_text(valid)
        self.git("add", "--", str(request))
        self.git("commit", "-m", "fixture review: reattest request")
        for args in (
            ("check",),
            ("close", "--agent", "Reviewer", "--model", "Model", "--summary", "audit"),
        ):
            result = subprocess.run(
                ["bun", "run", "plans:close", args[0], str(self.path), *args[1:]],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        updated = request.read_text()
        self.assertIn("../plans/archive/fixture.md", updated)
        self.assertEqual(
            records.read_inventory(updated)[1]["attestation"]["body_sha256"], body_hash
        )
        self.assertEqual(
            records.attestation_digests(*records.read_inventory(updated))[0], body_hash
        )

    def test_markdown_examples_can_contain_inner_fences(self):
        text = "````markdown\n```json\n{}\n```\n[example](missing.md)\n````\n[real](real.md)\n"
        result = close.sub_links(lambda m: m[0].upper(), text)
        self.assertIn("[example](missing.md)", result)
        self.assertTrue(result.endswith("[REAL](REAL.MD)\n"))

    def test_task_commits_already_on_base_count(self):
        self.ready()
        self.implement()
        self.git("switch", "main")
        self.git("merge", "--ff-only", "plan/fixture")
        self.git("switch", "plan/fixture")
        index = Path("specification/plans/README.md")
        index.write_text(index.read_text() + "\n")
        self.git("add", ".")
        self.git("commit", "-m", "fixture review: record reopened audit")
        self.assertNotIn("Missing commit", "\n".join(close.commit_errors(self.path)))
        self.git("commit", "--allow-empty", "-m", "unrelated work")
        self.assertIn("Invalid commit subject", "\n".join(close.commit_errors(self.path)))

    def main_conflict(self, files, merged="main"):
        """Implement FILES on the plan branch and change them on main, so a merge conflicts."""
        self.ready()
        for name in files:
            Path(name).write_text("plan\n")
        self.implement()
        self.git("switch", "-c", "side" if merged != "main" else "main-work", "main")
        for name in files:
            Path(name).write_text("main\n")
        self.git("add", *files)
        self.git("commit", "-m", "fixture T1: change on the merged side")
        if merged == "main":
            self.git("switch", "main")
            self.git("merge", "--ff-only", "main-work")
        self.git("switch", "plan/fixture")

    def record_fixes(self, entries):
        text = self.path.read_text().replace("## Review fixes\nNone.\n", "## Review fixes\n")
        lines = "".join(f"- [{mark}] **{rid}** {rest}. Test: ok.\n" for rid, mark, rest in entries)
        self.path.write_text(text.replace("## Review fixes\n", f"## Review fixes\n{lines}"))

    def resolve(
        self, files, entries, merged="main", subject="fixture R1: resolve conflicts with main"
    ):
        result = subprocess.run(["git", "merge", "--no-commit", merged], capture_output=True)
        self.assertEqual(result.returncode, 1)
        for name in files:
            Path(name).write_text("resolved\n")
        self.record_fixes(entries)
        self.git("add", *files, str(self.path))
        self.git("commit", "-m", subject)

    def missing(self):
        return [e for e in close.commit_errors(self.path) if e.startswith("Missing commit")]

    def test_main_conflict_merge_is_the_commit_of_a_group_of_one(self):
        self.main_conflict(["a.txt"])
        self.resolve(["a.txt"], [("R1", "x", "`a.txt` `main-conflict` — resolve")])
        self.assertEqual(self.missing(), [])

    def test_main_conflict_merge_is_the_commit_of_a_group_of_two(self):
        self.main_conflict(["a.txt", "b.txt"])
        self.resolve(
            ["a.txt", "b.txt"],
            [
                ("R1", "x", "`a.txt` `main-conflict` — resolve"),
                ("R2", "x", "`b.txt` `main-conflict` — resolve"),
            ],
        )
        self.assertEqual(self.missing(), [])

    def test_main_conflict_entries_completed_after_the_merge_count(self):
        self.main_conflict(["a.txt", "b.txt"])
        open_entries = [
            ("R1", " ", "`a.txt` `main-conflict` — resolve"),
            ("R2", " ", "`b.txt` `main-conflict` — resolve"),
        ]
        self.resolve(["a.txt", "b.txt"], open_entries)
        # Only completed entries count, so the open group still lacks its commits.
        self.assertEqual(self.missing(), ["Missing commit for R1", "Missing commit for R2"])
        self.path.write_text(self.path.read_text().replace("- [ ] **R", "- [x] **R"))
        self.git("add", str(self.path))
        self.git("commit", "-m", "fixture R1: record the verified conflict resolution")
        self.assertEqual(self.missing(), [])
        self.assertTrue(close.conflict_merge_entries(self.path.read_text(), "fixture", "main"))

    def test_merge_whose_second_parent_is_not_on_main_does_not_count(self):
        self.main_conflict(["a.txt", "b.txt"], merged="side")
        self.resolve(
            ["a.txt", "b.txt"],
            [
                ("R1", "x", "`a.txt` `main-conflict` — resolve"),
                ("R2", "x", "`b.txt` `main-conflict` — resolve"),
            ],
            merged="side",
        )
        self.assertEqual(self.missing(), ["Missing commit for R1", "Missing commit for R2"])

    def test_merge_counts_only_for_completed_main_conflict_entries_it_resolves(self):
        self.main_conflict(["a.txt", "b.txt"])
        self.resolve(
            ["a.txt", "b.txt"],
            [
                ("R1", "x", "`a.txt` `main-conflict` — resolve"),
                ("R2", "x", "`b.txt` — fix without the main-conflict symbol"),
                ("R3", "x", "`c.txt` `main-conflict` — a path the merge did not resolve"),
            ],
        )
        self.assertEqual(self.missing(), ["Missing commit for R2", "Missing commit for R3"])

    def test_session_branch_on_plan_tip_is_accepted(self):
        self.ready()
        self.implement()
        self.git("switch", "-c", "claude/session")
        self.assertEqual(close.closure_errors(self.path), [])
        self.git("switch", "main")
        self.git("switch", "-c", "claude/stale")
        self.assertIn("Wrong plan branch", "\n".join(close.closure_errors(self.path)))
        self.git("switch", "--detach", "plan/fixture")
        self.assertIn("Wrong plan branch", "\n".join(close.closure_errors(self.path)))

    def test_identity_matches_all_implementation_rows(self):
        self.assertFalse(hasattr(close, "eligible_identity"))
        for index, task in enumerate(("T1", "R1", "Implement")):
            with self.subTest(task=task):
                if index:
                    self.tearDown()
                    self.setUp()
                self.ready()
                self.implement()
                if task != "T1":
                    self.path.write_text(
                        self.path.read_text().replace(
                            "| T1 | Builder (Model) |", f"| {task} | Builder (Model) |"
                        )
                    )
                    self.git("add", ".")
                    self.git("commit", "-m", "fixture review: align log row")
                dest = close.close(self.path, "builder", "model", "audit")
                self.assertEqual(review.metadata(dest.read_text())["status"], "archived")
                self.assertIn("**Implementation verified by:** builder (model) |", dest.read_text())

    def test_legacy_links_and_rollback(self):
        self.path.write_text(
            "# Legacy\n**Status:** Implemented as the initial milestone.\n\n[up](../guide.md#section) ![img](../asset.png) [url](https://example.org) [file](file:thing) [frag](#x) [absolute](/x)\n"
        )
        Path("specification/guide.md").write_text("guide")
        Path("specification/asset.png").write_bytes(b"image")
        Path("specification/README.md").write_text("[plan](plans/fixture.md#part)\n")
        Path("vendor").mkdir()
        Path("vendor/skip.md").write_text("[plan](../specification/plans/fixture.md)\n")
        Path("node_modules").mkdir()
        Path("node_modules/skip.md").write_text("[plan](../specification/plans/fixture.md)\n")
        self.git("add", ".")
        dest = close.archive_legacy(self.path)
        text = dest.read_text()
        self.assertIn("../../guide.md#section", text)
        self.assertIn("../../asset.png", text)
        for skipped in ("https://example.org", "file:thing", "#x", "/x"):
            self.assertIn(skipped, text)
        self.assertIn("plans/archive/fixture.md#part", Path("specification/README.md").read_text())
        self.assertIn("../specification/plans/fixture.md", Path("vendor/skip.md").read_text())
        self.assertIn("../specification/plans/fixture.md", Path("node_modules/skip.md").read_text())
        self.assertIn("| archived |", Path("specification/plans/README.md").read_text())

    def test_missing_target_rolls_back(self):
        self.path.write_text(
            "# Legacy\n**Status:** Implemented milestone\n\n[missing](missing.md)\n"
        )
        before = self.path.read_bytes()
        index = Path("specification/plans/README.md")
        index_before = index.read_bytes()
        with self.assertRaisesRegex(ValueError, "unresolved link"):
            close.archive_legacy(self.path)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(index_before, index.read_bytes())
        self.assertFalse((self.path.parent / "archive" / self.path.name).exists())

    def test_legacy_archive_rejects_draft(self):
        with self.assertRaises(ValueError):
            close.archive_legacy(self.path)

    def test_identity_aliases_compare_against_stored_rows(self):
        for index, (stored_id, closer_agent, closer_model, expected) in enumerate(
            (
                ("claude-code (Opus)", "Claude Code", "Opus", "Claude Code (Opus)"),
                ("claude-code (Opus)", "claude", "OPUS", "Claude Code (OPUS)"),
                ("claude-code (Opus)", " CLAUDE CODE ", "opus", "Claude Code (opus)"),
                ("Unknown Tool (x)", "unknown tool", "X", "unknown tool (X)"),
            )
        ):
            with self.subTest(closer=(closer_agent, closer_model)):
                if index:
                    self.tearDown()
                    self.setUp()
                self.ready()
                self.implement()
                self.path.write_text(
                    self.path.read_text().replace(
                        "| T1 | Builder (Model) |", f"| T1 | {stored_id} |"
                    )
                )
                self.git("add", ".")
                self.git("commit", "-m", "fixture review: set stored identity")
                dest = close.close(self.path, closer_agent, closer_model, "audit")
                self.assertIn(f"**Implementation verified by:** {expected} |", dest.read_text())

    def run_close(self, *argv, env=None):
        clean = {k: v for k, v in os.environ.items() if k not in {"AGENT_NAME", "AGENT_MODEL"}}
        clean.update(env or {})
        base = ["close_plan", "close", str(self.path), "--summary", "audit"]
        with patch.dict(os.environ, clean, clear=True), patch("sys.argv", [*base, *argv]):
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                return close.main()

    def prepared(self):
        self.ready()
        self.implement()

    def assert_closes_as(self, argv, env, expected):
        self.prepared()
        self.assertEqual(self.run_close(*argv, env=env), 0)
        archived = Path("specification/plans/archive/fixture.md")
        self.assertIn(f"**Implementation verified by:** {expected} |", archived.read_text())

    def test_close_accepts_complete_flags(self):
        self.assert_closes_as(("--agent", "Reviewer", "--model", "Flag"), {}, "Reviewer (Flag)")

    def test_close_accepts_complete_env(self):
        self.assert_closes_as((), {"AGENT_NAME": "chatgpt", "AGENT_MODEL": "Env"}, "Codex (Env)")

    def test_close_accepts_flag_env_combination_with_flag_precedence(self):
        self.assert_closes_as(
            ("--model", "Flag"),
            {"AGENT_NAME": "gemini", "AGENT_MODEL": "Env"},
            "Google Antigravity (Flag)",
        )

    def test_close_accepts_alias_of_implementation_identity(self):
        for index, (argv, env, expected) in enumerate(
            (
                (("--agent", "builder", "--model", "MODEL"), {}, "builder (MODEL)"),
                ((), {"AGENT_NAME": " Builder ", "AGENT_MODEL": "model"}, "Builder (model)"),
            )
        ):
            with self.subTest(argv=argv, env=env):
                if index:
                    self.tearDown()
                    self.setUp()
                self.prepared()
                self.assertEqual(self.run_close(*argv, env=env), 0)
                archived = Path("specification/plans/archive/fixture.md")
                self.assertTrue(archived.is_file())
                self.assertIn(f"**Implementation verified by:** {expected} |", archived.read_text())

    def test_close_bad_identity_writes_nothing(self):
        self.prepared()
        before = self.path.read_bytes()
        cases = (
            ((), {}),
            (("--agent", "Closer"), {}),
            (("--model", "M"), {}),
            (("--agent", "", "--model", "M"), {}),
            (("--agent", "Closer", "--model", "  "), {}),
            (("--agent", "A,B", "--model", "M"), {}),
            (("--agent", "Closer", "--model", "M\nX"), {}),
            (("--agent", "Closer", "--model", "M (x)"), {}),
            ((), {"AGENT_NAME": "Closer", "AGENT_MODEL": ""}),
        )
        for argv, env in cases:
            with self.subTest(argv=argv, env=env):
                self.assertEqual(self.run_close(*argv, env=env), 1)
                self.assertEqual(before, self.path.read_bytes())
                self.assertFalse(Path("specification/plans/archive/fixture.md").exists())


class SidecarCloseTests(unittest.TestCase):
    """Closing a plan that keeps its history in a sidecar moves both files."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.temp.name)
        self.git("init", "-b", "main")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Fixture")
        Path(".gitignore").write_text("/.agent-workflow/\n")
        Path("specification/plans/history").mkdir(parents=True)
        self.path = Path("specification/plans/fixture.md")
        self.sidecar = Path("specification/plans/history/fixture.md")
        text = plan()
        marker = "## Implementation and verification log"
        head, tail = text[: text.index(marker)], text[text.index(marker) :]
        lines = head.splitlines()
        pointer = "**History:** [history/fixture.md](history/fixture.md)"
        self.path.write_text("\n".join(lines[:8] + [pointer, ""] + lines[8:]) + "\n")
        self.sidecar.write_text(
            "# History: Fixture plan\n\n**Plan:** [../fixture.md](../fixture.md)\n\n"
            "See [the other plan](../other.md).\n\n" + tail
        )
        Path("specification/plans/other.md").write_text("# Other\n")
        Path("specification/plans/README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n| [fixture](fixture.md) | draft | Author (Model) | — | fixture |\n"
        )
        self.git("add", ".")
        self.git("commit", "-m", "import")
        self.git("switch", "-c", "plan/fixture")

    def tearDown(self):
        os.chdir(self.old)
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True)

    def test_consumer_wrapper_mixed_history_closure(self):
        script = WORKFLOW_ROOT / "global-skills/verify-implementation/scripts/close_plan.py"
        Path("package.json").write_text(
            json.dumps({"scripts": {"plans:close": f'python3 "{script}"'}}) + "\n"
        )
        self.git("switch", "-c", "session/mixed-author")
        self.git("add", "--", "package.json")
        self.git("commit", "-m", "fixture review: install wrapper")
        main = self.git("rev-parse", "main").stdout.strip()

        def candidate(name, subject):
            file = Path(name + ".txt")
            file.write_text(f"Accepted {name} work for this fixture and the dashboard consumer.\n")
            self.git("add", "--", str(file))
            self.git("commit", "-m", subject)
            return self.git("rev-parse", "HEAD").stdout.strip(), str(file)

        prep = candidate("preparation", "prepare: earlier specification")
        neighbor = Path("specification/plans/neighbor.md")
        history = Path("specification/plans/history/neighbor.md")
        content = plan().replace("Goal.", "Goal. See [owner](fixture.md#goal).")
        cut = content.index("## Implementation and verification log")
        lines = content[:cut].splitlines()
        neighbor.write_text(
            "\n".join(
                lines[:8]
                + ["**History:** [history/neighbor.md](history/neighbor.md)", ""]
                + lines[8:]
            )
            + "\n"
        )
        history.write_text(
            "# History: Neighbor\n\n**Plan:** [../neighbor.md](../neighbor.md)\n\n" + content[cut:]
        )
        index = Path("specification/plans/README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        CloseTests.ready(self)
        self.path.write_text(
            self.path.read_text()
            .replace("- [ ] Done", "- [x] Done")
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
        )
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
            self.assertEqual(tasks.main(), 0)
        self.git("add", "--", "specification")
        self.git("commit", "-m", "fixture plan: implement without task subject")
        dependency_plan = Path("specification/plans/dependency.md")
        dependency_plan.write_text(plan().replace("# Fixture plan", "# Dependency plan"))
        index.write_text(
            index.read_text()
            + "| [dependency](dependency.md) | draft | Author (Model) | — | dependency |\n"
        )
        review.record(dependency_plan, "submit", "Author", "Model", "")
        review.record(dependency_plan, "approve", "Reviewer", "Model", "reviewed")
        self.git("add", "--", str(dependency_plan), str(index))
        self.git("commit", "-m", "fixture review: approve dependency plan")
        dependency_source = self.git("rev-parse", "HEAD").stdout.strip()
        dependency_approval = dependency_plan.read_bytes()
        dep = candidate("dependency", "dependency: approved work")
        Path("implementation.txt").write_text("interleaved implementation\n")
        self.git("add", "--", "implementation.txt")
        self.git("commit", "-m", "fixture T2: interleaved implementation")
        shared = candidate("shared", "shared: reusable work")
        approval = review.metadata(self.path.read_text())["digest"]
        citing_before, history_before = neighbor.read_bytes(), history.read_bytes()
        closing_history = self.sidecar.read_bytes()
        heading_proof = close.prove_heading(self.path.read_text(), "goal")
        with self.assertRaisesRegex(ValueError, "review history"):
            review.check(neighbor.read_text(), require_ready=True)
        review.check(review.read(neighbor), require_ready=True)

        def cli(command, *args, succeeds=True):
            result = subprocess.run(
                ["bun", "run", "plans:close", command, str(self.path), *args],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode == 0, succeeds, result.stdout + result.stderr)
            return result.stdout + result.stderr

        def refuse_all(expected):
            head = self.git("rev-parse", "HEAD").stdout
            status = self.git("status", "--porcelain").stdout
            for command in ("commits", "check", "close"):
                args = (
                    ("--agent", "Reviewer", "--model", "Model", "--summary", "blocked")
                    if command == "close"
                    else ()
                )
                self.assertIn(expected, cli(command, *args, succeeds=False))
                self.assertEqual(self.git("rev-parse", "HEAD").stdout, head)
                self.assertEqual(self.git("status", "--porcelain").stdout, status)
                self.assertTrue(self.path.is_file())
                self.assertFalse(Path("specification/plans/archive/fixture.md").exists())
                self.assertEqual(neighbor.read_bytes(), citing_before)
                self.assertEqual(history.read_bytes(), history_before)

        refuse_all("Invalid commit subject")
        records = []
        for category, (commit, source) in zip(
            ("preparation", "dependency", "shared"), (prep, dep, shared)
        ):
            source_commit = commit
            if category == "dependency":
                source_commit, source = dependency_source, str(dependency_plan)
            output = cli(
                "record-inherited-commit",
                "--commit",
                commit,
                "--expect-main",
                main,
                "--expect-plan-hash",
                approval,
                "--maintainer",
                "Maintainer",
                "--category",
                category,
                "--owner",
                category,
                "--source-commit",
                source_commit,
                "--source-path",
                source,
                "--source-line",
                "1",
                "--contributor",
                "Earlier contributor",
                "--contributor-session",
                "refs/heads/session/mixed-author",
                "--reason",
                f"{category} is accepted input consumed by this plan's Goal and the dashboard consumer",
            )
            record = output.split("RECORDED: ", 1)[1].splitlines()[0]
            self.git("add", "--", record)
            self.git("commit", "-m", "fixture review: record inherited commit")
            records.append(record)
        refuse_all("verifier")
        self.git("switch", "-c", "session/mixed-verifier")
        evidence = {}
        for (commit, _), record in zip((prep, dep, shared), records):
            output = cli(
                "attest-inherited-commit",
                "--commit",
                commit,
                "--approval",
                Path(record).stem,
                "--agent",
                "Reviewer",
                "--model",
                "Model",
                "--session",
                "refs/heads/session/mixed-verifier",
                "--independence",
                "I did not contribute; authorship and source were reviewed.",
                "--command",
                "bun run focused",
                "--evidence",
                "PASS focused verification",
            )
            attestation = output.split("ATTESTED: ", 1)[1].splitlines()[0]
            self.git("add", "--", attestation)
            self.git("commit", "-m", "fixture review: attest inherited commit")
            evidence[record] = Path(record).read_bytes()
            evidence[attestation] = Path(attestation).read_bytes()
        refuse_all("Missing commit for T1")
        Path("t1.txt").write_text("required task\n")
        self.git("add", "--", "t1.txt")
        self.git("commit", "-m", "fixture T1: required task")
        tip = self.git("rev-parse", "HEAD").stdout.strip()
        self.assertIn("PASS", cli("commits"))
        self.assertIn("PASS", cli("check"))
        self.git("switch", "-c", "session/mixed-unlisted")
        candidate("unlisted", "unlisted: no decision")
        refuse_all("Invalid commit subject")
        self.git("switch", "session/mixed-verifier")
        self.git("branch", "-f", "main", prep[0])
        refuse_all("stale main")
        self.git("branch", "-f", "main", main)
        self.git("switch", "-c", "session/mixed-blocker")
        self.path.write_text(self.path.read_text().replace("- [x] Complete", "- [ ] Complete"))
        self.git("add", "--", str(self.path))
        self.git("commit", "-m", "fixture review: outstanding check")
        self.assertIn("PASS", cli("commits"))
        self.assertIn("Unchecked item", cli("check", succeeds=False))
        self.assertIn(
            "Unchecked item",
            cli(
                "close",
                "--agent",
                "Reviewer",
                "--model",
                "Model",
                "--summary",
                "blocked",
                succeeds=False,
            ),
        )
        self.assertFalse(Path("specification/plans/archive/fixture.md").exists())
        self.git("switch", "session/mixed-verifier")
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), tip)
        before_history = self.git("log", "--format=%H%x00%s", "HEAD").stdout
        self.assertIn("PASS", cli("check"))
        self.assertIn(
            "ARCHIVED",
            cli(
                "close",
                "--agent",
                "Reviewer",
                "--model",
                "Model",
                "--summary",
                "mixed history verified",
            ),
        )
        self.assertEqual(self.git("log", "--format=%H%x00%s", "HEAD").stdout, before_history)
        for file, data in evidence.items():
            self.assertEqual(Path(file).read_bytes(), data)
        self.assertEqual(
            neighbor.read_bytes(),
            citing_before.replace(b"fixture.md#goal", b"archive/fixture.md#goal"),
        )
        self.assertEqual(history.read_bytes(), history_before)
        self.assertEqual(dependency_plan.read_bytes(), dependency_approval)
        review.check(review.read(dependency_plan), require_ready=True)
        review.check(review.read(neighbor), require_ready=True)
        archived_history = Path("specification/plans/archive/history/fixture.md").read_bytes()
        self.assertIn(b"Closed: mixed history verified", archived_history)
        self.assertIn(b"| T1 | Builder (Model) | Done |", closing_history)
        self.assertIn(b"| T1 | Builder (Model) | Done |", archived_history)
        archived_plan = Path("specification/plans/archive/fixture.md").read_text()
        self.assertEqual(close.prove_heading(archived_plan, "goal"), heading_proof)

    def citing_plan(self):
        neighbor = Path("specification/plans/neighbor.md")
        history = Path("specification/plans/history/neighbor.md")
        text = plan().replace("Goal.", "Goal. [one](fixture.md#goal) [two](fixture.md#goal).")
        marker = text.index("## Implementation and verification log")
        lines = text[:marker].splitlines()
        neighbor.write_text(
            "\n".join(
                lines[:8]
                + ["**History:** [history/neighbor.md](history/neighbor.md)", ""]
                + lines[8:]
            )
            + "\n"
        )
        history.write_text(
            "# History: Neighbor\n\n**Plan:** [../neighbor.md](../neighbor.md)\n\n" + text[marker:]
        )
        index = Path("specification/plans/README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        CloseTests.ready(self)
        CloseTests.implement(self)
        return neighbor, history

    def test_protected_citing_sidecar_is_preserved(self):
        for status in ("ready", "implemented"):
            with self.subTest(status=status):
                self.tearDown()
                self.setUp()
                neighbor, history = self.citing_plan()
                if status == "implemented":
                    neighbor.write_text(
                        neighbor.read_text().replace("**Status:** ready", "**Status:** implemented")
                    )
                    index = Path("specification/plans/README.md")
                    index.write_text(
                        index.read_text().replace(
                            "| [neighbor](neighbor.md) | ready |",
                            "| [neighbor](neighbor.md) | implemented |",
                        )
                    )
                    self.git("add", str(neighbor), str(index))
                    self.git("commit", "-m", "fixture review: implement neighbor")
                before, history_before = neighbor.read_bytes(), history.read_bytes()
                self.assertEqual(close.closure_errors(self.path), [])
                close.close(self.path, "Reviewer", "Model", "audit")
                self.assertEqual(
                    neighbor.read_bytes(),
                    before.replace(b"fixture.md#goal", b"archive/fixture.md#goal"),
                )
                self.assertEqual(history.read_bytes(), history_before)
                review.check(review.read(neighbor), require_ready=True)

    def test_citing_history_drift_and_final_snapshot_refuse(self):
        neighbor, history = self.citing_plan()
        before = history.read_bytes()
        history.write_bytes(before + b"drift\n")
        with self.assertRaisesRegex(ValueError, "history check failed"):
            close.archive_changes(Path.cwd(), self.path, self.path.read_text())
        history.write_bytes(before)
        original = close.check_citing_snapshot

        def mutate_index(root, dependencies):
            self.git("update-index", "--chmod=+x", str(history))
            original(root, dependencies)

        with patch.object(close, "check_citing_snapshot", side_effect=mutate_index):
            with self.assertRaisesRegex(ValueError, "mode mismatch"):
                close.close(self.path, "Reviewer", "Model", "audit")
        self.assertEqual(history.read_bytes(), before)
        self.assertTrue(self.path.exists())
        self.assertFalse(Path("specification/plans/archive/fixture.md").exists())

    def test_citing_worktree_mode_drift_refuses_preview_and_close(self):
        neighbor, history = self.citing_plan()
        request = Path("specification/requests/2026-01-01-fixture.md")
        request.parent.mkdir()
        body = (
            "# Request\n\n**Status:** planned\n**Upstream plan:** [Fixture](../plans/fixture.md)\n\n"
            "## Capability needed\n\nDeferred fixture capability.\n\n"
        )
        inventory = {
            "schema": 1,
            "owners": ["fixture"],
            "items": [
                {
                    "item": "Q1",
                    "passage": "Deferred fixture capability.",
                    "state": "deferred",
                    "reason": "Outside delivery",
                    "key": "fixture-capability",
                    "source": "workflow:request/2026-01-01-fixture#Q1",
                }
            ],
        }
        body_hash, items_hash = records.attestation_digests(body, inventory)
        inventory["attestation"] = {
            "complete": True,
            "reviewer": "Reviewer (Model)",
            "utc": NOW,
            "body_sha256": body_hash,
            "inventory_sha256": items_hash,
        }
        request.write_text(
            body + "## Request dispositions\n\n```json\n" + json.dumps(inventory) + "\n```\n"
        )
        self.git("add", "--", str(request))
        self.git("commit", "-m", "fixture review: attest request")
        self.git("config", "core.filemode", "false")
        index = Path("specification/plans/README.md")
        paths = (self.path, self.sidecar, neighbor, history, request, index)
        before = {path: path.read_bytes() for path in paths}
        index_before = self.git("ls-files", "--stage").stdout
        history.chmod(0o755)
        self.assertEqual(self.git("status", "--porcelain").stdout, "")
        self.assertIn(
            "worktree regular-file mode mismatch", "\n".join(close.closure_errors(self.path))
        )
        with self.assertRaisesRegex(ValueError, "worktree regular-file mode mismatch"):
            close.close(self.path, "Reviewer", "Model", "audit")
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.git("ls-files", "--stage").stdout, index_before)
        self.assertFalse(Path("specification/plans/archive/fixture.md").exists())
        self.assertFalse(Path("specification/requests/archive").exists())

        history.chmod(0o644)
        original = close.check_citing_snapshot

        def mutate_mode(root, dependencies):
            history.chmod(0o755)
            original(root, dependencies)

        with patch.object(close, "check_citing_snapshot", side_effect=mutate_mode):
            with self.assertRaisesRegex(ValueError, "worktree regular-file mode mismatch"):
                close.close(self.path, "Reviewer", "Model", "audit")
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.git("ls-files", "--stage").stdout, index_before)
        self.assertFalse(Path("specification/plans/archive/fixture.md").exists())
        self.assertFalse(Path("specification/requests/archive").exists())

    def test_matching_executable_citing_pair_is_allowed(self):
        neighbor, history = self.citing_plan()
        for file in (neighbor, history):
            file.chmod(0o755)
            self.git("update-index", "--chmod=+x", str(file))
        self.git("commit", "-m", "fixture review: executable citing pair")
        self.git("config", "core.filemode", "false")
        self.assertEqual(close.closure_errors(self.path), [])
        close.close(self.path, "Reviewer", "Model", "audit")
        self.assertTrue(history.stat().st_mode & 0o100)
        self.assertTrue(neighbor.stat().st_mode & 0o100)

    def test_citing_history_invalid_missing_and_staged_refuse(self):
        for case in ("invalid", "missing", "untracked", "staged"):
            with self.subTest(case=case):
                self.tearDown()
                self.setUp()
                neighbor, history = self.citing_plan()
                before = history.read_bytes()
                if case == "invalid":
                    history.write_bytes(before.replace(b"**Plan:**", b"**Wrong:**"))
                    self.git("add", str(history))
                    self.git("commit", "-m", "fixture review: invalid history")
                elif case == "missing":
                    history.unlink()
                elif case == "untracked":
                    self.git("rm", "--cached", str(history))
                    self.git("commit", "-m", "fixture review: remove history")
                else:
                    history.write_bytes(before + b"staged\n")
                    self.git("add", str(history))
                with self.assertRaisesRegex(ValueError, "history check failed"):
                    close.archive_changes(Path.cwd(), self.path, self.path.read_text())
                self.assertTrue(self.path.exists())
                self.assertFalse(Path("specification/plans/archive/fixture.md").exists())

    def test_worktree_history_change_at_commit_refuses(self):
        neighbor, history = self.citing_plan()
        before = history.read_bytes()
        original = plan_operations.Operation.commit

        def mutate(operation, changes):
            history.write_bytes(before + b"changed\n")
            return original(operation, changes)

        with patch.object(plan_operations.Operation, "commit", mutate):
            with self.assertRaisesRegex(ValueError, "changed operation path"):
                close.close(self.path, "Reviewer", "Model", "audit")
        self.assertTrue(self.path.exists())
        self.assertFalse(Path("specification/plans/archive/fixture.md").exists())

    def test_close_archives_plan_and_sidecar_together(self):
        CloseTests.ready(self)
        CloseTests.implement(self)
        self.assertEqual(close.closure_errors(self.path), [])
        destination = close.close(self.path, "Reviewer", "Model", "audit")
        archived = Path("specification/plans/archive/history/fixture.md")
        self.assertEqual(destination, Path.cwd() / "specification/plans/archive/fixture.md")
        self.assertTrue(archived.is_file())
        self.assertFalse(self.path.exists())
        self.assertFalse(self.sidecar.exists())
        plan_text, history_text = destination.read_text(), archived.read_text()
        self.assertIn("**History:** [history/fixture.md](history/fixture.md)\n\n", plan_text)
        self.assertIn("**Plan:** [../fixture.md](../fixture.md)", history_text)
        self.assertIn("Closed: audit", history_text)
        self.assertNotIn("Closed: audit", plan_text)
        self.assertIn("[the other plan](../../other.md)", history_text)
        self.assertEqual(validate_plan.validate(destination)[0], [])
        review.check(review.read(destination))
        self.assertIn("| archived |", Path("specification/plans/README.md").read_text())

    def test_unresolved_links_in_recorded_history_stay_literal(self):
        # Reproduces samata-ml v1-docs-integrity: a review row recorded before the
        # gate refused link syntax quoted a badge example that resolves nowhere.
        CloseTests.ready(self)
        quoted = "Badge example [![i](a.svg)][r] and [rows](missing/rows.md#x) were quoted"
        history = self.sidecar.read_text()
        header = (
            "| Reviewed (UTC) | Agent (model) | Decision | Findings |\n| --- | --- | --- | --- |\n"
        )
        row = f"| {NOW} | Earlier (Model) | changes-requested | {quoted} |\n"
        self.assertIn(header, history)
        self.sidecar.write_text(history.replace(header, header + row))
        self.git("add", ".")
        self.git("commit", "-m", "fixture review: recorded history")
        CloseTests.implement(self)
        self.assertEqual(close.closure_errors(self.path), [])
        close.close(self.path, "Reviewer", "Model", "audit")
        archived = Path("specification/plans/archive/history/fixture.md").read_text()
        self.assertIn(row, archived)
        self.assertIn("[the other plan](../../other.md)", archived)

    def test_unresolved_plan_body_link_still_refuses_closure(self):
        target = Path("specification/plans/data-ingestion.md")
        target.write_text("# Data ingestion\n")
        self.path.write_text(
            self.path.read_text().replace(
                "Context.", "Context. See [data-ingestion.md](data-ingestion.md)."
            )
        )
        self.git("add", ".")
        self.git("commit", "-m", "fixture plan: link")
        CloseTests.ready(self)
        target.unlink()
        self.git("add", "--all", "--", "specification/plans")
        self.git("commit", "-m", "fixture T1: remove target")
        CloseTests.implement(self)
        with self.assertRaisesRegex(ValueError, "unresolved link data-ingestion.md"):
            close.close(self.path, "Reviewer", "Model", "audit")
        self.assertTrue(self.path.is_file())
        self.assertTrue(self.sidecar.is_file())
        self.assertFalse(Path("specification/plans/archive").exists())

    def test_links_to_the_sidecar_from_other_files_are_rewritten(self):
        Path("docs").mkdir()
        notes = Path("docs/notes.md")
        notes.write_text("See [history](../specification/plans/history/fixture.md).\n")
        CloseTests.ready(self)
        CloseTests.implement(self)
        self.assertEqual(close.closure_errors(self.path), [])
        close.close(self.path, "Reviewer", "Model", "audit")
        self.assertEqual(
            notes.read_text(),
            "See [history](../specification/plans/archive/history/fixture.md).\n",
        )
        tracked = self.git("ls-files", "-co", "--exclude-standard", "--", "*.md").stdout.split()
        for name in (n for n in tracked if Path(n).is_file()):
            self.assertNotIn("plans/history/fixture.md", Path(name).read_text(), name)

    def test_protected_citation_of_the_sidecar_refuses_closure(self):
        neighbor = Path("specification/plans/neighbor.md")
        neighbor.write_text(plan().replace("Goal.", "Goal. See [history](history/fixture.md)."))
        index = Path("specification/plans/README.md")
        index.write_text(
            index.read_text()
            + "| [neighbor](neighbor.md) | draft | Author (Model) | — | neighbor |\n"
        )
        review.record(neighbor, "submit", "Author", "Model", "")
        review.record(neighbor, "approve", "Reviewer", "Model", "reviewed")
        CloseTests.ready(self)
        CloseTests.implement(self)
        errors = "\n".join(close.closure_errors(self.path))
        self.assertIn("points to the plan history sidecar", errors)
        with self.assertRaisesRegex(ValueError, "points to the plan history sidecar"):
            close.close(self.path, "Reviewer", "Model", "audit")
        self.assertTrue(self.sidecar.is_file())
        self.assertTrue(self.path.is_file())
        self.assertFalse(Path("specification/plans/archive").exists())


if __name__ == "__main__":
    unittest.main()
