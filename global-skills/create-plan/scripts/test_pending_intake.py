"""Disposable, real-Git model of the legacy pending request protocol.

This is not an autonomous skill invocation.  Every repository and mutation it
creates belongs to a fresh temporary parent; the candidate checkout is read-only.
"""

from contextlib import redirect_stderr, redirect_stdout
from datetime import date
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import unittest
from unittest import mock


SOURCE = Path(__file__).resolve().parents[3]
WRAPPER = "global-skills/implement/scripts/git_land.py"
GUIDANCE = (
    "global-skills/create-plan/SKILL.md",
    "global-skills/create-plan/references/pending-intake.md",
    "docs/WORKFLOW.md",
    "docs/consumer-adoption.md",
    "templates/samata-ml-AGENTS.md",
    "templates/web-ml-AGENTS.md",
    "templates/samata-ml-onboarding.md",
    "templates/web-ml-onboarding.md",
)
TEMPLATE = "global-skills/create-plan/assets/upstream-request.md"
MARKERS = (
    "rebase-merge",
    "rebase-apply",
    "MERGE_HEAD",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "sequencer",
)
REAL_RUN = subprocess.run


class PendingFixture(unittest.TestCase):
    def capture_stage(self, stage, operation):
        try:
            return operation()
        except BaseException:
            self.log.append(f"{stage} failure before cleanup:\n{traceback.format_exc()}")
            raise

    def _callSetUp(self):
        self.log = []
        return self.capture_stage("setup", super()._callSetUp)

    def _callTestMethod(self, method):
        return self.capture_stage(
            "test", lambda: super(PendingFixture, self)._callTestMethod(method)
        )

    @classmethod
    def setUpClass(cls):
        cls.source_before = cls.source_state()

    @classmethod
    def tearDownClass(cls):
        if cls.source_before != cls.source_state():
            raise AssertionError("fixture changed source checkout HEAD, index or status")

    @staticmethod
    def source_state():
        def git(*args):
            result = REAL_RUN(
                ["git", "-C", str(SOURCE), *args],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
            return result.stdout

        return (
            git("rev-parse", "HEAD"),
            git("diff", "--cached", "--binary"),
            git("--no-optional-locks", "status", "--porcelain", "--untracked-files=all"),
        )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pending-intake-")
        if not hasattr(self, "log"):
            self.log = []
        self.setup_done = False
        self.addCleanup(self.setup_diagnostics)
        self.parent = Path(self.temp.name).resolve()
        self.assertFalse(SOURCE.is_relative_to(self.parent))
        self.assertFalse(self.parent.is_relative_to(SOURCE))
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(
            {
                "XDG_CONFIG_HOME": str(self.parent / "config"),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_TERMINAL_PROMPT": "0",
                "LC_ALL": "C",
            }
        )
        self.web = self.parent / "web"
        self.samata = self.parent / "samata"
        self.web.mkdir()
        self.samata.mkdir()
        for repo in (self.web, self.samata):
            self.git(repo, "init", "-b", "main")
            self.git(repo, "config", "user.name", "Fixture")
            self.git(repo, "config", "user.email", "fixture@example.invalid")
            self.git(repo, "config", "core.hooksPath", str(self.parent / "empty-hooks"))
            self.git(repo, "config", "commit.gpgsign", "false")
            self.git(repo, "config", "rerere.enabled", "false")
            self.git(repo, "config", "gc.auto", "0")
            self.git(repo, "config", "maintenance.auto", "false")
        self.put(self.web, ".gitignore", "/specification/requests/.pending/\n")
        self.put(
            self.web,
            "specification/requests/README.md",
            "Retain decisions. Keep main in primary.\n",
        )
        self.put(self.web, "specification/plans/README.md", "# Plans\n")
        for path in (*GUIDANCE, TEMPLATE, WRAPPER):
            self.put(self.web, path, (SOURCE / path).read_text())
        self.put(
            self.web,
            "package.json",
            '{"private":true,"scripts":{"git:sync":"python3 global-skills/implement/scripts/git_land.py sync","git:land":"python3 global-skills/implement/scripts/git_land.py land"}}\n',
        )
        self.git(
            self.web,
            "add",
            "--",
            ".gitignore",
            "specification/requests/README.md",
            "specification/plans/README.md",
            *GUIDANCE,
            TEMPLATE,
            WRAPPER,
            "package.json",
        )
        self.git(self.web, "commit", "-m", "fixture seed")
        self.put(self.samata, "AGENTS.md", f"Upstream primary: {self.web}\n")
        self.git(self.samata, "add", "--", "AGENTS.md")
        self.git(self.samata, "commit", "-m", "fixture seed")
        self.producer = self.parent / "nested" / "producer"
        self.a, self.b = self.parent / "session-a", self.parent / "session-b"
        self.git(
            self.samata, "worktree", "add", "-b", "session/producer", str(self.producer), "main"
        )
        for path, branch in ((self.a, "session/a"), (self.b, "session/b")):
            self.git(self.web, "worktree", "add", "-b", branch, str(path), "main")
        self.pending = self.web / "specification/requests/.pending"
        self.pending.mkdir()
        self.assertIn(
            f"worktree {self.web}\n", self.git(self.a, "worktree", "list", "--porcelain").stdout
        )
        self.assertTrue(
            self.git(
                self.web, "check-ignore", "specification/requests/.pending/probe.md"
            ).returncode
            == 0
        )
        self.assertEqual(
            self.git(self.web, "check-attr", "merge", "--", "specification/requests/probe.md")
            .stdout.strip()
            .split(": ")[-1],
            "unspecified",
        )
        for path in (self.web, self.samata, self.a, self.b, self.producer):
            common = Path(
                self.git(
                    path, "rev-parse", "--path-format=absolute", "--git-common-dir"
                ).stdout.strip()
            ).resolve()
            self.assertTrue(common.is_relative_to(self.parent))
        self.setup_done = True

    def setup_diagnostics(self):
        if not self.setup_done:
            print(
                f"\n--- PENDING INTAKE setup failure {self.id()} ---\n" + "\n".join(self.log),
                flush=True,
            )
            self.temp.cleanup()

    def tearDown(self):
        print(f"\n--- PENDING INTAKE {self.id()} ---", flush=True)
        print(
            f"scenario={self._testMethodName}; assertions execute in test body; all Git commands below include exit status",
            flush=True,
        )
        print("\n".join(self.log), flush=True)
        print("--- END PENDING INTAKE ---", flush=True)
        self.temp.cleanup()

    def put(self, root, path, content):
        target = root / path
        self.assertTrue(target.resolve().is_relative_to(self.parent))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def run_cmd(self, cwd, argv, check=True):
        self.assertTrue(Path(cwd).resolve().is_relative_to(self.parent))
        try:
            result = REAL_RUN(
                argv, cwd=cwd, env=self.env, capture_output=True, text=True, timeout=30
            )
        except subprocess.TimeoutExpired as error:
            self.log.append(
                f"cwd={cwd} argv={argv!r} timed out: stdout={error.stdout!r} stderr={error.stderr!r}"
            )
            raise
        self.log.append(
            f"cwd={cwd} argv={argv!r} exit={result.returncode}\nstdout={result.stdout}stderr={result.stderr}"
        )
        if check:
            self.assertEqual(result.returncode, 0, self.log[-1])
        return result

    def git(self, root, *args, check=True):
        return self.run_cmd(root, ["git", *args], check)

    def cli(self, root, action, check=True):
        result = self.run_cmd(root, [sys.executable, str(root / WRAPPER), action, "main"], check)
        if check and action == "land":
            self.assertIn("OK: landed", result.stdout)
        return result

    def head(self, root, ref="HEAD"):
        return self.git(root, "rev-parse", ref).stdout.strip()

    def request(self, name):
        return f"specification/requests/{name}"

    def body(self):
        return (
            "# Upstream request: synthetic capability\n\n**Status:** open | **Requested:** 2026-01-01T00:00:00Z\n"
            "**From:** fixture | **Consumer plan:** —\n**Upstream plan:** —\n\n"
            "## Capability needed\nText\n\n> **Status:** open\n> **Upstream plan:** —\n\n## Why it is generally useful\nText\n\n"
            "## Consumer context\nText\n\n## Suggested acceptance\n- Text\n\n## Constraints and open questions\n- Text\n"
        )

    def produce(self, name):
        target = self.pending / name
        with target.open("x", encoding="utf-8") as stream:
            stream.write(self.body())
        return target

    def valid_name(self, name):
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md", name)
        if not match:
            return False
        try:
            date.fromisoformat(match.group(1))
            return True
        except ValueError:
            return False

    def header(self, text):
        lines = text.splitlines(keepends=True)
        if len(lines) < 5:
            return None
        status = re.fullmatch(r"\*\*Status:\*\* (\w+) \| \*\*Requested:\*\* (.+)\n", lines[2])
        origin = re.fullmatch(r"\*\*From:\*\* (.+) \| \*\*Consumer plan:\*\* (.+)\n", lines[3])
        plan = re.fullmatch(r"\*\*Upstream plan:\*\* (.+)\n", lines[4])
        return (lines, status.group(1), plan.group(1)) if status and origin and plan else None

    def body_valid(self, data):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return False
        parsed = self.header(text)
        return bool(
            parsed
            and parsed[1] == "open"
            and all(
                heading in text.splitlines()
                for heading in (SOURCE / TEMPLATE).read_text().splitlines()
                if heading.startswith("## ")
            )
        )

    def registration(self, configured, name="probe.md"):
        if not configured or Path(configured).resolve() != self.web:
            return "invalid primary registration"
        lines = self.git(self.a, "worktree", "list", "--porcelain").stdout.splitlines()
        if lines[0] != f"worktree {self.web}" or "branch refs/heads/main" not in lines[:4]:
            return "main not held by primary"
        for part in (self.web / "specification", self.web / "specification/requests", self.pending):
            if part.is_symlink():
                return "symlinked inbox"
        if not self.pending.is_dir():
            return "missing inbox"
        if name is not None:
            ignored = self.git(
                self.web,
                "check-ignore",
                "-v",
                f"specification/requests/.pending/{name}",
                check=False,
            )
            if ignored.returncode or ":/specification/requests/.pending/\t" not in ignored.stdout:
                return "unignored inbox"
        return "ok"

    def submit(self, configured, name, data):
        result = self.registration(configured, None)
        if result != "ok":
            return result
        if not self.valid_name(name) or not self.body_valid(data):
            return "invalid request"
        result = self.registration(configured, name)
        if result != "ok":
            return result
        target = self.pending / name
        try:
            with target.open("xb") as stream:
                stream.write(data)
        except FileExistsError:
            return "pending basename exists"
        return self.request(name)

    def history(self, name):
        return bool(
            self.git(
                self.web, "log", "--full-history", "--format=%H", "main", "--", self.request(name)
            ).stdout.strip()
        )

    def select(self, name=None):
        if name is not None and not self.valid_name(name):
            return "invalid name", name
        registration = self.registration(str(self.web), name if name is not None else "probe.md")
        if registration != "ok":
            return registration, name
        if name:
            final = self.web / self.request(name)
            if (
                self.git(
                    self.web, "ls-files", "--error-unmatch", "--", self.request(name), check=False
                ).returncode
                == 0
            ):
                parsed = self.header(final.read_text())
                status = parsed[1] if parsed else "unknown"
                return ("tracked" if status == "open" else f"decided: {status}"), name
            if self.history(name):
                return "history", name
            candidates = [self.pending / name]
        else:
            tracked = self.git(
                self.web, "ls-files", "specification/requests/*.md"
            ).stdout.splitlines()
            for path in sorted(tracked):
                if path.endswith("/README.md"):
                    continue
                parsed = self.header((self.web / path).read_text())
                if parsed and parsed[1] == "open":
                    return "tracked", Path(path).name
            candidates = sorted(self.pending.iterdir())
        for candidate in candidates:
            registration = self.registration(str(self.web), candidate.name)
            if registration != "ok":
                return registration, candidate.name
            if (
                not self.valid_name(candidate.name)
                or candidate.is_symlink()
                or not candidate.is_file()
            ):
                if name:
                    return "unsafe or missing request", name
                self.log.append(f"selection skipped unsafe name: {candidate.name}")
                continue
            if self.history(candidate.name):
                continue
            if (self.web / self.request(candidate.name)).exists():
                return "migration required", candidate.name
            if self.body_valid(candidate.read_bytes()):
                return "pending", candidate.name
            if name:
                return "invalid request body", name
            self.log.append(f"selection skipped malformed body: {candidate.name}")
        return "none", name

    def import_request(self, root, name):
        kind, selected = self.select(name)
        if kind != "pending":
            return f"not eligible: {kind}"
        destination = root / self.request(selected)
        if any(
            p.is_symlink()
            for p in (root, root / "specification", root / "specification/requests", destination)
        ) or not destination.resolve().is_relative_to(self.parent):
            return "symlinked destination"
        if destination.exists():
            return "destination exists"
        self.put(root, self.request(selected), (self.pending / selected).read_text())
        return "imported"

    def migrate(self, name):
        if not self.valid_name(name):
            return "invalid migration"
        registration = self.registration(str(self.web), name)
        if registration != "ok":
            return registration
        source = self.web / self.request(name)
        target = self.pending / name
        if (
            any(
                p.is_symlink()
                for p in (
                    self.web / "specification",
                    self.web / "specification/requests",
                    source,
                    self.pending,
                    target,
                )
            )
            or not source.resolve().is_relative_to(self.web)
            or not target.resolve().is_relative_to(self.parent)
        ):
            return "invalid migration"
        if (
            self.git(
                self.web, "ls-files", "--error-unmatch", "--", self.request(name), check=False
            ).returncode
            == 0
        ):
            return "tracked request"
        if (
            source.is_symlink()
            or not source.is_file()
            or not self.valid_name(name)
            or not self.body_valid(source.read_bytes())
            or self.history(name)
        ):
            return "invalid migration"
        try:
            with target.open("xb") as stream:
                stream.write(source.read_bytes())
        except FileExistsError:
            return "pending basename exists"
        source.unlink()
        return "migrated"

    def snapshot(self, *paths):
        return (
            self.head(self.web, "main"),
            self.head(self.a),
            self.head(self.b),
            tuple(
                (
                    self.git(root, "diff", "--cached").stdout,
                    self.git(
                        root,
                        "--no-optional-locks",
                        "status",
                        "--porcelain",
                        "--untracked-files=all",
                    ).stdout,
                )
                for root in (self.web, self.a, self.b)
            ),
            tuple(
                (
                    p.is_symlink(),
                    os.readlink(p) if p.is_symlink() else None,
                    p.exists(),
                    p.read_bytes() if p.is_file() else None,
                )
                for p in paths
            ),
        )

    def refusal(self, expected, operation, *paths):
        before = self.snapshot(*paths)
        actual = operation()
        self.assertEqual(actual, expected)
        self.assertEqual(self.snapshot(*paths), before)
        self.log.append(
            f"refusal={actual!r}; refs, staged paths, status and supplied bytes unchanged"
        )

    def decision(self, root, name, outcome, sidecar="plan", reason="No"):
        self.cli(root, "sync")
        rel = self.request(name)
        ref = self.git(root, "symbolic-ref", "HEAD").stdout.strip()
        request = root / rel
        if not request.exists():
            self.assertEqual(self.import_request(root, name), "imported")
        submission = request.read_text()
        self.assertTrue(self.body_valid(submission.encode()))
        lines, status, _ = self.header(submission)
        self.assertEqual(status, "open")
        lines[2] = lines[2].replace("**Status:** open", f"**Status:** {outcome}", 1)
        if outcome == "planned":
            lines[4] = "**Upstream plan:** [plan](../plans/example.md)\n"
        text = "".join(lines)
        text += f"\n**Decision session:** `{ref}`\n"
        paths = [rel]
        if outcome == "planned":
            plan = f"# Example plan\n\n**Status:** draft\n\n## Goal\n{sidecar}\n"
            self.put(root, "specification/plans/example.md", plan)
            self.put(
                root,
                "specification/plans/README.md",
                f"# Plans\n[example](example.md) — {sidecar}\n",
            )
            paths += ["specification/plans/example.md", "specification/plans/README.md"]
        else:
            text += f"\nDeclined: {reason}\n"
        self.put(root, rel, text)
        self.git(root, "add", "--", *paths)
        slug = name[11:-3]
        subject = (
            f"example plan: plan {slug}"
            if outcome == "planned"
            else f"docs: decline upstream request {slug}"
        )
        self.git(root, "commit", "-m", subject)
        self.assertEqual(
            self.git(root, "show", "-s", "--format=%s", "HEAD").stdout.strip(), subject
        )
        expected_paths = [rel] + (
            ["specification/plans/example.md", "specification/plans/README.md"]
            if outcome == "planned"
            else []
        )
        self.assertEqual(
            set(self.git(root, "show", "--format=", "--name-only", "HEAD").stdout.splitlines()),
            set(expected_paths),
        )
        self.assertEqual(self.git(root, "show", f"HEAD:{rel}").stdout, text)
        self.assertIn(f"**Decision session:** `{ref}`", text)
        self.assertIn("**Status:** " + outcome, text)
        self.assertIn(
            "[plan](../plans/example.md)" if outcome == "planned" else f"Declined: {reason}", text
        )
        receipt_lines = text.splitlines(keepends=True)
        original_lines = submission.splitlines(keepends=True)
        self.assertEqual(receipt_lines[3], original_lines[3])
        self.assertEqual(receipt_lines[5 : len(original_lines)], original_lines[5:])
        self.assertEqual(
            receipt_lines[2],
            original_lines[2].replace("**Status:** open", f"**Status:** {outcome}", 1),
        )
        self.assertEqual(
            receipt_lines[4],
            "**Upstream plan:** [plan](../plans/example.md)\n"
            if outcome == "planned"
            else original_lines[4],
        )
        if outcome == "planned":
            self.assertIn(
                "[example](example.md)",
                self.git(root, "show", "HEAD:specification/plans/README.md").stdout,
            )
            self.assertEqual(
                self.git(root, "show", "HEAD:specification/plans/example.md").stdout, plan
            )
        self.log.append(
            f"decision assertions passed: subject={subject}; paths={paths}; status={outcome}; ref={ref}"
        )
        return self.head(root), ref, paths

    def clean(self, root):
        for args in (
            ("diff", "--cached"),
            ("diff",),
            ("--no-optional-locks", "status", "--porcelain"),
        ):
            self.assertEqual(self.git(root, *args).stdout, "")
        for marker in MARKERS:
            path = Path(
                self.git(
                    root, "rev-parse", "--path-format=absolute", "--git-path", marker
                ).stdout.strip()
            )
            self.assertFalse(path.exists(), str(path))

    def preland(self, name, session=None):
        self.assertEqual(
            self.git(self.web, "symbolic-ref", "HEAD").stdout.strip(), "refs/heads/main"
        )
        self.assertFalse((self.web / self.request(name)).exists())
        self.assertEqual(
            self.git(
                self.web, "log", "--full-history", "--format=%H", "main", "--", self.request(name)
            ).stdout,
            "",
        )
        if session:
            self.assertEqual(
                self.git(
                    session,
                    "log",
                    "--full-history",
                    "--format=%H",
                    "main",
                    "--",
                    self.request(name),
                ).stdout,
                "",
            )
            self.log.append(
                f"pre-land check passed for {self.git(session, 'symbolic-ref', 'HEAD').stdout.strip()}: canonical path and history absent, primary holds main"
            )
        for root in (self.web, self.a, self.b):
            self.clean(root)

    def adjudicate(
        self,
        name,
        winner,
        winner_tip,
        loser,
        loser_tip,
        loser_ref,
        expected_paths,
        original,
        base,
        final_tip=None,
    ):
        final_tip = final_tip or winner_tip
        self.assertEqual(self.head(self.web, "main"), final_tip)
        self.assertEqual(self.git(self.web, "diff", final_tip, "main").stdout, "")
        self.assertEqual(
            self.git(
                self.web, "merge-base", "--is-ancestor", loser_tip, "main", check=False
            ).returncode,
            1,
        )
        self.assertEqual(
            self.git(self.web, "merge-base", "--is-ancestor", winner_tip, "main").returncode, 0
        )
        changes = self.git(
            self.web, "show", "--format=", "--name-status", winner_tip
        ).stdout.splitlines()
        self.assertEqual({line.split("\t")[-1] for line in changes}, set(expected_paths))
        receipt = self.git(self.web, "show", f"main:{self.request(name)}").stdout
        self.assertIn(self.git(winner, "symbolic-ref", "HEAD").stdout.strip(), receipt)
        self.assertEqual(
            self.git(self.web, "show", f"{winner_tip}:{self.request(name)}").stdout.replace(
                "../plans/example.md",
                "../plans/archive/example.md" if final_tip != winner_tip else "../plans/example.md",
            ),
            receipt,
        )
        self.git(self.web, "log", "--full-history", "--format=%H", "main", "--", self.request(name))
        self.assertEqual(self.head(loser), loser_tip)
        self.assertEqual(self.head(loser, loser_ref), loser_tip)
        self.assertEqual(self.git(loser, "symbolic-ref", "HEAD").stdout.strip(), loser_ref)
        self.assertEqual((self.pending / name).read_bytes(), original)
        self.log.append(
            f"original sha256={hashlib.sha256(original).hexdigest()} base/winner/final/loser={base}/{winner_tip}/{final_tip}/{loser_tip}"
        )
        self.assertIn(
            f"worktree {self.web}\nHEAD {final_tip}\nbranch refs/heads/main",
            self.git(self.web, "worktree", "list", "--porcelain").stdout,
        )
        self.assertEqual(
            self.git(
                self.web, "check-ignore", f"specification/requests/.pending/{name}"
            ).returncode,
            0,
        )
        for root in (self.web, self.a, self.b, self.samata, self.producer):
            self.clean(root)
        self.log.append(
            "race assertions passed: winner receipt, ancestry, primary holder, original hash and five clean checkouts"
        )

    def archive(self, name):
        (self.web / "specification/plans/archive").mkdir(exist_ok=True)
        self.git(
            self.web,
            "mv",
            "specification/plans/example.md",
            "specification/plans/archive/example.md",
        )
        receipt = self.web / self.request(name)
        original_receipt = receipt.read_text()
        receipt_lines, _, _ = self.header(original_receipt)
        self.assertEqual(receipt_lines[4], "**Upstream plan:** [plan](../plans/example.md)\n")
        receipt_lines[4] = "**Upstream plan:** [plan](../plans/archive/example.md)\n"
        receipt.write_text("".join(receipt_lines))
        self.put(
            self.web, "specification/plans/README.md", "# Plans\n[example](archive/example.md)\n"
        )
        self.git(
            self.web,
            "add",
            "--",
            self.request(name),
            "specification/plans/README.md",
            "specification/plans/archive/example.md",
        )
        self.git(self.web, "commit", "-m", "fixture archive")
        self.assertIn(
            "[example](archive/example.md)",
            self.git(self.web, "show", "main:specification/plans/README.md").stdout,
        )
        self.assertIn(
            "[plan](../plans/archive/example.md)",
            self.git(self.web, "show", f"main:{self.request(name)}").stdout,
        )
        archived = self.git(self.web, "show", f"main:{self.request(name)}").stdout
        expected = original_receipt.splitlines(keepends=True)
        expected[4] = "**Upstream plan:** [plan](../plans/archive/example.md)\n"
        self.assertEqual(archived, "".join(expected))
        self.assertIn("> **Status:** open\n> **Upstream plan:** —\n", archived)
        self.assertTrue((self.web / "specification/plans/archive/example.md").is_file())

    def run_pre_rebase_race(self, name, winning, losing, archive=False):
        original = self.produce(name).read_bytes()
        base = self.head(self.web)
        winner_tip, _, paths = self.decision(self.a, name, winning, "winner")
        loser_tip, loser_ref, loser_paths = self.decision(self.b, name, losing, "loser")
        for root, tip, expected in ((self.a, winner_tip, paths), (self.b, loser_tip, loser_paths)):
            self.assertEqual(self.git(root, "rev-parse", f"{tip}^").stdout.strip(), base)
            self.assertEqual(
                set(self.git(root, "diff", "--name-only", base, tip).stdout.splitlines()),
                set(expected),
            )
        self.preland(name, self.a)
        self.preland(name, self.b)
        self.log.append(
            f"race base={base} winner={winner_tip} loser={loser_tip} ref={loser_ref}; both pre-land checks passed"
        )
        self.cli(self.a, "land")
        final_tip = winner_tip
        if archive:
            self.archive(name)
            final_tip = self.head(self.web)
        result = self.cli(self.b, "land", check=False)
        self.assertEqual(result.returncode, 1)
        for fragment in (
            "BLOCKED: Rebase of session/b onto main conflicted and was aborted:",
            "git rebase main",
            "git rebase --abort",
            "Abort exit status 0",
            "CONFLICT (add/add)",
            self.request(name),
            "could not apply",
        ):
            self.assertIn(fragment, result.stderr)
        self.assertNotIn("GIT WRITE DENIED:", result.stderr)
        self.assertIn(f"CONFLICT (add/add): Merge conflict in {self.request(name)}", result.stderr)
        self.adjudicate(
            name, self.a, winner_tip, self.b, loser_tip, loser_ref, paths, original, base, final_tip
        )

    def test_race_plan_against_decline_before_rebase(self):
        self.run_pre_rebase_race("2026-01-01-plan-decline.md", "planned", "declined")

    def test_race_agreeing_plans_after_archive(self):
        self.run_pre_rebase_race("2026-01-02-agreeing-plans.md", "planned", "planned", archive=True)

    def test_race_identical_declines_before_rebase(self):
        self.run_pre_rebase_race("2026-01-03-identical-declines.md", "declined", "declined")

    def test_race_after_sync_before_fast_forward(self):
        name = "2026-01-04-after-sync.md"
        original = self.produce(name).read_bytes()
        base = self.head(self.web)
        winner_tip, _, paths = self.decision(self.a, name, "planned", "winner")
        loser_tip, loser_ref, loser_paths = self.decision(self.b, name, "declined")
        for root, tip, expected in ((self.a, winner_tip, paths), (self.b, loser_tip, loser_paths)):
            self.assertEqual(self.git(root, "rev-parse", f"{tip}^").stdout.strip(), base)
            self.assertEqual(
                set(self.git(root, "diff", "--name-only", base, tip).stdout.splitlines()),
                set(expected),
            )
        self.preland(name, self.a)
        self.preland(name, self.b)
        self.log.append(
            f"race base={base} winner={winner_tip} loser={loser_tip} ref={loser_ref}; both pre-land checks passed"
        )
        spec = importlib.util.spec_from_file_location("pending_fixture_git_land", self.b / WRAPPER)
        module = importlib.util.module_from_spec(spec)
        # Keep the temporary checkout clean when importing its copied wrapper.
        with (
            mock.patch.dict(os.environ, self.env, clear=True),
            mock.patch.object(sys, "dont_write_bytecode", True),
        ):
            spec.loader.exec_module(module)
        intercepted = []

        def intercept(argv, *args, **kwargs):
            expected = ["git", "-C", str(self.web), "merge", "--ff-only", loser_tip]
            if list(argv) == expected:
                intercepted.append(list(argv))
                self.assertEqual(self.head(self.b), loser_tip)
                self.assertEqual(self.head(self.web, "main"), base)
                self.log.append(
                    f"after sync, before merge: argv={argv!r} loser={loser_tip} main={base}"
                )
                # Raw Git deliberately violates the cooperative wrapper lock;
                # this keeps the external race while wrappers now serialise.
                self.git(self.web, "merge", "--ff-only", winner_tip)
                self.assertEqual(self.head(self.web, "main"), winner_tip)
            kwargs.setdefault("timeout", 30)
            result = REAL_RUN(argv, *args, **kwargs)
            self.log.append(
                f"wrapper argv={argv!r} exit={result.returncode} stdout={result.stdout!r} stderr={result.stderr!r}"
            )
            return result

        out, err = io.StringIO(), io.StringIO()
        old = Path.cwd()
        try:
            os.chdir(self.b)
            with (
                mock.patch.dict(os.environ, self.env, clear=True),
                mock.patch.object(module.subprocess, "run", intercept),
                redirect_stdout(out),
                redirect_stderr(err),
            ):
                status = module.main(["land", "main"])
        finally:
            os.chdir(old)
        self.log.append(
            f"in-process wrapper land main exit={status}\nstdout={out.getvalue()}stderr={err.getvalue()}"
        )
        self.assertEqual(len(intercepted), 1)
        self.assertEqual(status, 1)
        self.assertIn(f"BLOCKED: Could not fast-forward main in {self.web}:", err.getvalue())
        self.assertIn("Not possible to fast-forward", err.getvalue())
        self.assertNotIn("GIT WRITE DENIED:", err.getvalue())
        self.adjudicate(
            name, self.a, winner_tip, self.b, loser_tip, loser_ref, paths, original, base
        )

    def test_planned_pickup_and_repeated_noop(self):
        name = "2026-02-01-planned.md"
        base = self.head(self.web)
        registration = (self.producer / "AGENTS.md").read_text().split(": ", 1)[1].strip()
        self.assertEqual(registration, str(self.web))
        self.assertEqual(self.submit(registration, name, self.body().encode()), self.request(name))
        self.log.append(
            f"producer reported={self.request(name)}; storage=specification/requests/.pending/{name}"
        )
        original = (self.pending / name).read_bytes()
        self.assertEqual(
            (self.pending / name).relative_to(self.web).as_posix(),
            f"specification/requests/.pending/{name}",
        )
        self.assertEqual(self.head(self.web), base)
        self.assertFalse((self.web / self.request(name)).exists())
        self.cli(self.a, "sync")
        self.assertEqual(self.select(), ("pending", name))
        self.assertEqual(self.import_request(self.a, name), "imported")
        self.assertEqual(
            (self.a / self.request(name)).read_bytes(), (self.pending / name).read_bytes()
        )
        tip, _, paths = self.decision(self.a, name, "planned")
        self.assertEqual(
            self.git(self.a, "show", "-s", "--format=%s", tip).stdout.strip(),
            "example plan: plan planned",
        )
        self.preland(name)
        self.cli(self.a, "land")
        self.assertEqual((self.pending / name).read_bytes(), original)
        self.assertEqual(self.head(self.web, "main"), tip)
        self.assertEqual(
            set(self.git(self.web, "show", "--format=", "--name-only", tip).stdout.splitlines()),
            set(paths),
        )
        self.assertIn(
            "**Status:** planned", self.git(self.web, "show", f"main:{self.request(name)}").stdout
        )
        self.assertIn(
            "> **Status:** open\n> **Upstream plan:** —\n",
            self.git(self.web, "show", f"main:{self.request(name)}").stdout,
        )
        before = self.snapshot(self.pending / name, self.web / self.request(name))
        result = self.cli(self.a, "land", check=False)
        self.assertEqual(result.returncode, 0)
        self.assertIn("OK: nothing to land on main", result.stdout)
        self.assertEqual(self.snapshot(self.pending / name, self.web / self.request(name)), before)
        self.clean(self.a)
        self.clean(self.web)
        self.assertEqual(
            self.git(
                self.web, "log", "--reverse", "--format=%H", "main", "--", self.request(name)
            ).stdout.strip(),
            tip,
        )

    def test_decline_and_receipt_retention(self):
        name = "2026-02-02-declined.md"
        original = self.produce(name).read_bytes()
        tip, _, paths = self.decision(self.a, name, "declined", reason="outside vision")
        self.assertEqual(
            self.git(self.a, "show", "-s", "--format=%s", tip).stdout.strip(),
            "docs: decline upstream request declined",
        )
        self.preland(name)
        self.cli(self.a, "land")
        self.assertEqual(paths, [self.request(name)])
        self.assertEqual(
            self.git(self.web, "show", "--format=", "--name-only", tip).stdout.splitlines(), paths
        )
        self.assertIn(
            "outside vision", self.git(self.web, "show", f"main:{self.request(name)}").stdout
        )
        self.assertIn(
            "> **Status:** open\n> **Upstream plan:** —\n",
            self.git(self.web, "show", f"main:{self.request(name)}").stdout,
        )
        self.assertEqual((self.pending / name).read_bytes(), original)
        (self.pending / name).unlink()
        self.assertEqual(self.submit(str(self.web), name, original), self.request(name))
        self.refusal(
            ("decided: declined", name),
            lambda: self.select(name),
            self.pending / name,
            self.web / self.request(name),
        )
        self.assertEqual(self.select(), ("none", None))

    def test_selection_and_existing_tracked_open(self):
        tracked = "2026-02-03-existing.md"
        self.put(self.web, self.request(tracked), self.body())
        self.git(self.web, "add", "--", self.request(tracked))
        self.git(self.web, "commit", "-m", "seed tracked open")
        later, earlier = "2026-02-05-later.md", "2026-02-04-earlier.md"
        self.produce(later)
        self.produce(earlier)
        self.assertEqual(self.select(), ("tracked", tracked))
        self.assertEqual(self.select(later), ("pending", later))
        self.cli(self.a, "sync")
        self.decision(self.a, tracked, "planned")
        self.cli(self.a, "land")
        self.assertEqual(self.select(), ("pending", earlier))
        self.assertEqual(self.select(tracked), ("decided: planned", tracked))

        # These are model dispatch assertions; they do not invoke lifecycle skills.
        def dispatch(mode):
            return (
                "existing entry point"
                if mode in ("named-plan", "delegated-author")
                else self.select()
            )

        self.assertEqual(dispatch("named-plan"), "existing entry point")
        self.assertEqual(dispatch("delegated-author"), "existing entry point")

    def test_refused_submissions_and_selection(self):
        name = "2026-02-06-existing.md"
        existing = self.produce(name)
        unrelated = self.put(self.a, "unrelated.txt", "leave me alone\n")
        before = self.snapshot(existing, unrelated)
        self.refusal(
            "invalid request",
            lambda: self.submit(str(self.web), name, b"replacement"),
            existing,
            unrelated,
        )
        self.refusal(
            "pending basename exists",
            lambda: self.submit(str(self.web), name, self.body().encode()),
            existing,
            unrelated,
        )
        for bad_name, data in (
            ("2026-02-30-invalid.md", self.body().encode()),
            ("2026-02-07-Bad_slug.md", self.body().encode()),
            ("2026-02-08-invalid-utf8.md", b"\xff"),
            ("2026-02-09-incomplete.md", b"**Status:** open"),
            ("2026-02-10-closed.md", self.body().replace("open", "planned", 1).encode()),
            ("2026-01-01-opened.md", self.body().replace("open", "opened", 1).encode()),
            (
                "2026-01-02-quoted.md",
                (self.body().replace("open", "declined", 1) + "\n> **Status:** open\n").encode(),
            ),
        ):
            self.refusal(
                "invalid request",
                lambda: self.submit(str(self.web), bad_name, data),
                self.pending / bad_name,
                self.web / self.request(bad_name),
                existing,
                unrelated,
            )
            (self.pending / bad_name).write_bytes(data)
            before_bad = self.snapshot(self.pending / bad_name)
            expected = "invalid name" if not self.valid_name(bad_name) else "invalid request body"
            self.refusal(
                (expected, bad_name),
                lambda: self.select(bad_name),
                self.pending / bad_name,
                existing,
                unrelated,
            )
            self.assertEqual(self.snapshot(self.pending / bad_name), before_bad)
        self.refusal(
            ("invalid name", "../2026-02-01-escape.md"),
            lambda: self.select("../2026-02-01-escape.md"),
            existing,
            unrelated,
        )
        sentinel = self.put(self.parent, "sentinel", "safe\n")
        link = self.pending / "2026-01-03-link.md"
        link.symlink_to(sentinel)
        malformed = self.pending / "2026-01-01-opened.md"
        self.refusal(
            ("unsafe or missing request", link.name),
            lambda: self.select(link.name),
            link,
            sentinel,
            existing,
            unrelated,
        )
        before_select = self.snapshot(malformed, link, sentinel, existing, unrelated)
        log_start = len(self.log)
        self.assertEqual(self.select(), ("pending", name))
        selection_log = self.log[log_start:]
        self.assertIn(f"selection skipped malformed body: {malformed.name}", selection_log)
        self.assertIn(f"selection skipped unsafe name: {link.name}", selection_log)
        self.assertTrue(
            any(
                f"'specification/requests/.pending/{name}'" in entry
                and "'check-ignore', '-v'" in entry
                for entry in selection_log
            )
        )
        self.assertEqual(
            self.snapshot(malformed, link, sentinel, existing, unrelated), before_select
        )
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), sentinel.resolve())
        self.log.append(
            f"unnamed selection visited malformed={malformed.name} and unsafe={link.name}; selected={name}; bytes and link unchanged"
        )
        self.assertEqual(self.snapshot(existing, unrelated), before)
        self.assertEqual(sentinel.read_text(), "safe\n")
        self.assertEqual(self.git(self.a, "diff", "--cached").stdout, "")

    def test_registration_and_inbox_refusals(self):
        name = "2026-03-01-registration.md"
        data = self.body().encode()
        for registration in (None, "", str(self.samata), str(self.parent / "missing")):
            self.refusal(
                "invalid primary registration",
                lambda: self.submit(registration, name, data),
                self.pending / name,
            )
        self.pending.rmdir()
        self.refusal("missing inbox", lambda: self.submit(str(self.web), name, data))
        self.refusal(("missing inbox", None), lambda: self.select(), self.pending / name)
        sentinel = self.parent / "sentinel-dir"
        sentinel.mkdir()
        self.pending.symlink_to(sentinel, target_is_directory=True)
        self.refusal(
            "symlinked inbox", lambda: self.submit(str(self.web), name, data), sentinel / name
        )
        self.refusal(
            ("symlinked inbox", name),
            lambda: self.select(name),
            self.pending / name,
            sentinel / name,
        )
        self.assertEqual(list(sentinel.iterdir()), [])
        self.pending.unlink()
        self.pending.mkdir()
        requests = self.web / "specification/requests"
        saved = self.parent / "saved-requests"
        requests.rename(saved)
        requests.symlink_to(sentinel, target_is_directory=True)
        self.refusal(
            "symlinked inbox", lambda: self.submit(str(self.web), name, data), sentinel / name
        )
        self.assertEqual(list(sentinel.iterdir()), [])
        requests.unlink()
        saved.rename(requests)
        self.put(self.web, ".gitignore", "")
        self.refusal(
            "unignored inbox", lambda: self.submit(str(self.web), name, data), self.pending / name
        )
        self.put(self.web, ".gitignore", "/specification/requests/.pending/probe.md\n")
        self.refusal(
            "unignored inbox",
            lambda: self.submit(str(self.web), name, data),
            self.web / ".gitignore",
            self.pending / name,
        )
        candidate = self.pending / name
        candidate.write_bytes(data)
        self.refusal(
            ("unignored inbox", None), lambda: self.select(), candidate, self.web / ".gitignore"
        )
        self.refusal(
            ("unignored inbox", name), lambda: self.select(name), candidate, self.web / ".gitignore"
        )
        candidate.unlink()
        self.put(self.web, ".gitignore", "/specification/requests/.pending/\n")
        self.git(self.web, "switch", "--detach")
        self.refusal(
            "main not held by primary",
            lambda: self.submit(str(self.web), name, data),
            self.pending / name,
        )
        self.refusal(
            ("main not held by primary", name), lambda: self.select(name), self.pending / name
        )
        self.git(self.b, "switch", "main")
        self.refusal(
            "main not held by primary",
            lambda: self.submit(str(self.web), name, data),
            self.pending / name,
        )
        self.git(self.b, "switch", "session/b")
        self.git(self.web, "switch", "main")
        self.assertFalse((self.pending / name).exists())

    def test_unnamed_pickup_requires_rooted_ignore_before_selection(self):
        name = "2026-03-09-tracked-open.md"
        ignore = self.put(self.web, ".gitignore", "")
        unrelated = self.put(self.a, "unrelated.txt", "preserve\n")
        self.assertEqual(list(self.pending.iterdir()), [])
        self.refusal(
            ("unignored inbox", None),
            lambda: self.select(),
            ignore,
            self.pending / name,
            self.web / self.request(name),
            unrelated,
        )
        tracked = self.put(self.web, self.request(name), self.body())
        self.git(self.web, "add", "--", self.request(name))
        self.git(self.web, "commit", "-m", "fixture tracked open")
        self.refusal(
            ("unignored inbox", None),
            lambda: self.select(),
            ignore,
            tracked,
            self.pending / name,
            unrelated,
        )
        self.put(self.web, ".gitignore", "/specification/requests/.pending/\n")
        self.assertEqual(self.select(), ("tracked", name))
        self.log.append(
            f"unnamed preflight refused unignored empty inbox and tracked-open {name}; safe tracked selection restored"
        )

    def test_destination_and_migration_refusals(self):
        name = "2026-03-02-destination.md"
        pending = self.produce(name)
        destination = self.put(self.a, self.request(name), "existing session file\n")
        before = self.snapshot(pending, destination)
        self.refusal(
            "destination exists", lambda: self.import_request(self.a, name), pending, destination
        )
        self.assertEqual(self.snapshot(pending, destination), before)
        destination.unlink()
        self.put(self.a, self.request(name), "tracked destination\n")
        self.git(self.a, "add", "--", self.request(name))
        self.git(self.a, "commit", "-m", "fixture tracked destination")
        self.refusal(
            "destination exists", lambda: self.import_request(self.a, name), pending, destination
        )
        sentinel = self.put(self.parent, f"destination-sentinel/{name}", "safe\n")
        requests = self.a / "specification/requests"
        requests.rename(self.a / "specification/requests-saved")
        requests.symlink_to(sentinel.parent, target_is_directory=True)
        self.refusal(
            "symlinked destination",
            lambda: self.import_request(self.a, name),
            pending,
            requests,
            self.a / self.request(name),
            sentinel,
            self.a / "specification/requests-saved" / name,
        )
        requests.unlink()
        (self.a / "specification/requests-saved").rename(requests)
        alias = self.parent / "session-link"
        alias.symlink_to(self.a, target_is_directory=True)
        self.refusal(
            "symlinked destination",
            lambda: self.import_request(alias, name),
            pending,
            alias,
            alias / self.request(name),
            sentinel,
        )
        alias.unlink()
        old = self.put(self.web, self.request(name), self.body())
        before = self.snapshot(pending, old)
        self.refusal(
            "not eligible: migration required",
            lambda: self.import_request(self.a, name),
            pending,
            old,
        )
        self.refusal(("migration required", name), lambda: self.select(), pending, old, destination)
        self.log.append(
            f"unnamed selection reported migration required for {name}; pending and primary bytes retained"
        )
        self.refusal("pending basename exists", lambda: self.migrate(name), pending, old)
        self.assertEqual(self.snapshot(pending, old), before)
        pending.unlink()
        self.assertEqual(self.migrate(name), "migrated")
        self.assertFalse(old.exists())
        self.assertEqual(pending.read_text(), self.body())
        tracked = "2026-03-03-tracked.md"
        self.put(self.web, self.request(tracked), self.body())
        self.git(self.web, "add", "--", self.request(tracked))
        self.git(self.web, "commit", "-m", "tracked request")
        self.refusal(
            "tracked request",
            lambda: self.migrate(tracked),
            self.web / self.request(tracked),
            self.pending / tracked,
        )
        self.assertTrue((self.web / self.request(tracked)).exists())
        invalid = "2026-03-07-invalid.md"
        invalid_path = self.put(self.web, self.request(invalid), "not a request\n")
        self.refusal(
            "invalid migration", lambda: self.migrate(invalid), invalid_path, self.pending / invalid
        )
        migration = "2026-03-08-symlink.md"
        source = self.put(self.web, self.request(migration), self.body())
        saved_pending = self.parent / "saved-pending"
        self.pending.rename(saved_pending)
        migration_sentinel = self.put(self.parent, f"migration-sentinel/{migration}", "safe\n")
        self.pending.symlink_to(migration_sentinel.parent, target_is_directory=True)
        self.refusal(
            "symlinked inbox",
            lambda: self.migrate(migration),
            source,
            self.pending,
            self.pending / migration,
            migration_sentinel,
            saved_pending / migration,
        )
        self.pending.unlink()
        saved_pending.rename(self.pending)

    def test_legacy_history_and_archive_receipt(self):
        legacy = "2026-03-04-legacy.md"
        self.put(self.web, self.request(legacy), self.body())
        self.git(self.web, "add", "--", self.request(legacy))
        self.git(self.web, "commit", "-m", "old request")
        self.git(self.web, "rm", "--", self.request(legacy))
        self.git(self.web, "commit", "-m", "remove old request")
        self.produce(legacy)
        self.refusal(
            ("history", legacy),
            lambda: self.select(legacy),
            self.pending / legacy,
            self.web / self.request(legacy),
        )
        self.assertEqual(self.select(), ("none", None))
        name = "2026-03-05-archive.md"
        original = self.produce(name).read_bytes()
        tip, _, _ = self.decision(self.a, name, "planned")
        self.cli(self.a, "land")
        self.archive(name)
        (self.pending / name).unlink()
        self.assertEqual(self.submit(str(self.web), name, original), self.request(name))
        self.refusal(
            ("decided: planned", name),
            lambda: self.select(name),
            self.pending / name,
            self.web / self.request(name),
        )
        self.assertEqual(self.select(), ("none", None))
        self.assertIn("archive/example.md", (self.web / self.request(name)).read_text())
        self.assertIn(
            "> **Status:** open\n> **Upstream plan:** —\n",
            self.git(self.web, "show", f"main:{self.request(name)}").stdout,
        )
        self.assertEqual(
            self.git(self.web, "merge-base", "--is-ancestor", tip, "main").returncode, 0
        )

    def test_obstructed_landing_preserves_original(self):
        name = "2026-03-06-obstruction.md"
        original = self.produce(name).read_bytes()
        tip, _, _ = self.decision(self.a, name, "declined")
        self.preland(name)
        obstruction = self.put(self.web, self.request(name), "untracked obstruction\n")
        before = self.snapshot(self.pending / name, obstruction)
        result = self.cli(self.a, "land", check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("BLOCKED: Could not fast-forward main", result.stderr)
        self.assertIn("untracked working tree files", result.stderr)
        self.assertEqual(self.snapshot(self.pending / name, obstruction), before)
        self.assertEqual(self.head(self.a), tip)
        self.assertEqual(obstruction.read_text(), "untracked obstruction\n")
        self.assertEqual((self.pending / name).read_bytes(), original)
        self.log.append(
            "obstructed landing: refs, staged paths, status and original/obstruction bytes unchanged"
        )

    def test_candidate_guidance_and_scenario_map(self):
        self.log.append(f"Python runtime: {sys.version}")
        self.run_cmd(self.web, ["git", "--version"])
        self.run_cmd(self.web, ["bun", "--version"])
        clauses = {
            "global-skills/create-plan/SKILL.md": (
                "## Pending request intake",
                "create-only",
                "Decision session",
                "delegated author",
            ),
            "docs/WORKFLOW.md": (
                "specification/requests/.pending/",
                "first tracked",
                "permanently",
            ),
            "docs/consumer-adoption.md": (
                "Pending upstream requests",
                "standard text merge",
                "without overwriting",
            ),
            "templates/samata-ml-AGENTS.md": (
                "Primary web-ml checkout",
                "create-only",
                "nested worktrees",
            ),
            "templates/web-ml-AGENTS.md": ("Intake invariants", "primary checkout", "session ref"),
            "templates/samata-ml-onboarding.md": ("Pending upstream requests", "nested worktree"),
            "templates/web-ml-onboarding.md": (
                "Pending upstream requests",
                "/specification/requests/.pending/",
                "migrate",
            ),
        }
        for path, required in clauses.items():
            text = (SOURCE / path).read_text()
            for phrase in required:
                self.assertIn(phrase, text, f"{path}: {phrase}")
        for path in (
            *GUIDANCE,
            TEMPLATE,
            WRAPPER,
            "global-skills/create-plan/scripts/test_pending_intake.py",
        ):
            result = REAL_RUN(
                ["git", "-C", str(SOURCE), "hash-object", path],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
            self.log.append(f"candidate blob {path} {result.stdout.strip()}")
            if path != "global-skills/create-plan/scripts/test_pending_intake.py":
                self.assertEqual((self.web / path).read_bytes(), (SOURCE / path).read_bytes())
        self.log.extend(
            (
                "MAP planned/noop: create-plan Pending request intake 1-6; WORKFLOW boundary; web-ml AGENTS Requests",
                "MAP decline/retention: create-plan Pending request intake 4-6; web-ml AGENTS Intake invariants",
                "MAP selection/tracked/dispatch: create-plan Workflow 1 and Pending request intake 2; Delegated phase",
                "MAP validation/refusals: create-plan Workflow 3a and Pending request intake 1-3; samata-ml AGENTS boundary",
                "MAP migration/history/archive: consumer-adoption 4.1-4.3; both onboarding step 11-12; create-plan intake 2, 6",
                "MAP races/obstruction: create-plan Pending request intake 4-6; WORKFLOW boundary; web-ml AGENTS Intake invariants",
            )
        )

    def test_failure_diagnostics_before_cleanup(self):
        outer = self
        for stage in ("setup", "test"):
            output = io.StringIO()
            checkpoints = []

            class ControlledFailure(PendingFixture):
                def setUp(self):
                    self.temp = tempfile.TemporaryDirectory(
                        prefix="controlled-failure-", dir=outer.parent
                    )
                    self.parent = Path(self.temp.name).resolve()
                    self.env = outer.env
                    cleanup = self.temp.cleanup

                    def observed_cleanup():
                        checkpoints.append(output.getvalue())
                        cleanup()

                    self.temp.cleanup = observed_cleanup
                    self.setup_done = False
                    self.addCleanup(self.setup_diagnostics)
                    self.run_cmd(self.parent, ["git", "--version"])
                    if stage == "setup":
                        raise AssertionError("controlled setup failure")
                    self.setup_done = True

                def runTest(self):
                    raise AssertionError("controlled test failure")

            case = ControlledFailure("runTest")
            result = unittest.TestResult()
            with redirect_stdout(output):
                case.run(result)
            self.assertEqual(len(result.failures), 1)
            self.assertEqual(len(result.errors), 0)
            self.assertEqual(len(checkpoints), 1)
            self.assertIn(f"{stage} failure before cleanup:", checkpoints[0])
            self.assertIn(f"AssertionError: controlled {stage} failure", checkpoints[0])
            self.assertIn("argv=['git', '--version'] exit=0", checkpoints[0])
            self.assertFalse(case.parent.exists())
            self.log.append(
                f"controlled {stage} failure: cause and real Git output observed before temporary cleanup; expected failure contained\n{checkpoints[0]}"
            )
