#!/usr/bin/env python3
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import errno
import fcntl
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import git_land


def run(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


class Fixture(unittest.TestCase):
    init_args: tuple[str, ...] = ()
    resolve_base = True

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        if self.resolve_base:
            base = base.resolve()
        self.primary = base / "repo"
        self.primary.mkdir()
        run(self.primary, "init", "-b", "main", *self.init_args)
        run(self.primary, "config", "user.email", "fixture@example.invalid")
        run(self.primary, "config", "user.name", "Fixture")
        (self.primary / "specification").mkdir()
        (self.primary / "specification" / "plan.md").write_text("plan\n")
        (self.primary / "src.txt").write_text("source\n")
        run(self.primary, "add", ".")
        run(self.primary, "commit", "-m", "import")
        run(self.primary, "branch", "plan/x")
        self.session = base / "session"
        run(self.primary, "worktree", "add", "-b", "claude/session", str(self.session), "main")

    def tearDown(self):
        self.temp.cleanup()

    def commit(self, root, name, text, message="change"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        run(root, "add", name)
        run(root, "commit", "-m", message)
        return run(root, "rev-parse", "HEAD")


class FormatGateTests(Fixture):
    def setUp(self):
        super().setUp()
        self.binary = self.primary / "node_modules/.bin/prettier"
        self.binary.parent.mkdir(parents=True)
        self.binary.write_text(f"""#!{sys.executable}
import pathlib, sys
for path in sys.argv[sys.argv.index("--") + 1:]:
    if "unformatted" in pathlib.Path(path).read_text():
        print("unformatted", path, file=sys.stderr)
        sys.exit(1)
""")
        self.binary.chmod(0o755)
        (self.session / ".prettierrc").write_text("{}")

    def test_changed_files_pass_and_legacy_file_is_not_checked(self):
        (self.session / "old.js").write_text("unformatted")
        run(self.session, "add", "old.js")
        run(self.session, "commit", "-m", "old unformatted")
        run(self.primary, "branch", "-f", "plan/x", run(self.session, "rev-parse", "HEAD"))
        self.commit(self.session, "new.js", "formatted")
        head = run(self.session, "rev-parse", "HEAD")
        self.assertIn("landed", git_land.land(self.session, "plan/x"))
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), head)

    def test_unformatted_blocks_and_policy_precedes_check(self):
        self.commit(self.session, "bad.js", "unformatted")
        before = run(self.primary, "rev-parse", "main")
        with self.assertRaisesRegex(git_land.Blocked, "limited to specification"):
            git_land.land(self.session, "main")
        with self.assertRaisesRegex(git_land.Blocked, "formatting check failed.*prettier"):
            git_land.land(self.session, "main", approved=True)
        self.assertEqual(run(self.primary, "rev-parse", "main"), before)

    def test_main_spec_file_and_symlink(self):
        self.commit(self.session, "specification/good.js", "formatted")
        (self.session / "link.js").symlink_to("specification/good.js")
        run(self.session, "add", "link.js")
        run(self.session, "commit", "-m", "link")
        self.assertIn("landed", git_land.land(self.session, "main", approved=True))

    def test_missing_binary_fails_closed(self):
        self.commit(self.session, "good.js", "formatted")
        self.binary.unlink()
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            with self.assertRaisesRegex(git_land.Blocked, "prettier not found"):
                git_land.land(self.session, "plan/x")

    def test_type_change_to_regular_file_is_checked(self):
        link = self.session / "changed.js"
        link.symlink_to("src.txt")
        run(self.session, "add", "changed.js")
        run(self.session, "commit", "-m", "symlink")
        run(self.primary, "branch", "-f", "plan/x", run(self.session, "rev-parse", "HEAD"))
        link.unlink()
        self.commit(self.session, "changed.js", "unformatted")
        with self.assertRaisesRegex(git_land.Blocked, "formatting check failed"):
            git_land.land(self.session, "plan/x")

    def test_literal_bracket_filename_lands(self):
        self.commit(self.session, "group[a].js", "formatted")
        self.assertIn("landed", git_land.land(self.session, "plan/x"))

    def test_colon_prefixed_unformatted_path_cannot_bypass_landing(self):
        (self.session / ".gitignore").write_text("node_modules/\n")
        path = self.session / ":node_modules/probe.js"
        path.parent.mkdir()
        path.write_text("unformatted\n")
        run(self.session, "--literal-pathspecs", "add", "--", ":node_modules/probe.js")
        run(self.session, "commit", "-m", "literal path")
        before = run(self.primary, "rev-parse", "plan/x")
        with self.assertRaisesRegex(git_land.Blocked, "formatting check failed.*prettier"):
            git_land.land(self.session, "plan/x")
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), before)

    def test_single_file_copy_and_noop(self):
        self.assertIn("nothing to land", git_land.land(self.session, "plan/x"))
        standalone = Path(self.temp.name) / "git_land.py"
        shutil.copyfile(git_land.__file__, standalone)
        with mock.patch.object(git_land, "__file__", str(standalone)):
            self.commit(self.session, "good.js", "formatted")
            with self.assertRaisesRegex(git_land.Blocked, "sibling format_repo.py not found"):
                git_land.land(self.session, "plan/x")
            (self.session / ".prettierrc").unlink()
            self.assertIn("landed", git_land.land(self.session, "plan/x"))
            self.commit(self.session, "kernel.zig", "const x = 1;\n")
            with self.assertRaisesRegex(git_land.Blocked, "sibling format_repo.py not found"):
                git_land.land(self.session, "plan/x")

    def test_format_import_never_writes_bytecode(self):
        scripts = Path(self.temp.name) / "scripts"
        scripts.mkdir()
        source = Path(git_land.__file__).resolve().parent
        shutil.copyfile(source / "format_repo.py", scripts / "format_repo.py")
        self.commit(self.session, "good.js", "formatted")
        with mock.patch.object(git_land, "__file__", str(scripts / "git_land.py")):
            with mock.patch.object(sys, "dont_write_bytecode", False):
                self.assertIn("landed", git_land.land(self.session, "plan/x"))
                self.assertFalse(sys.dont_write_bytecode)
        self.assertFalse((scripts / "__pycache__").exists())

    def test_subject_landing_uses_pinned_paths_and_formatter_contents(self):
        old = run(self.primary, "rev-parse", "main")
        self.commit(self.session, ".prettierrc", "{}")
        self.commit(self.session, "outside.js", "unformatted\n")
        path = f"specification/plans/fix-authorisations/x/{old}/{'a' * 64}.subject-exception"
        head = self.commit(self.session, path, "synthetic evidence\n")
        fake = run(self.primary, "commit-tree", f"{old}^{{tree}}", "-p", old, "-m", "fake tree")
        run(self.primary, "replace", head, fake)
        with self.assertRaisesRegex(git_land.Blocked, "outside.js"):
            git_land.land(self.session, "main")

        snapshot = git_land.pinned_format_checkout

        def concurrent_worktree_edit(*args, **kwargs):
            (self.session / "outside.js").write_text("formatted in the worktree only\n")
            return snapshot(*args, **kwargs)

        with mock.patch.object(
            git_land, "pinned_format_checkout", side_effect=concurrent_worktree_edit
        ):
            with self.assertRaisesRegex(git_land.Blocked, "formatting check failed.*unformatted"):
                git_land.land(self.session, "main", approved=True)
        self.assertEqual(run(self.primary, "rev-parse", "main"), old)
        self.assertEqual(run(self.session, "--no-replace-objects", "rev-parse", "HEAD"), head)


class SubjectEvidenceLandTests(Fixture):
    def evidence(self, root, suffix="subject-exception"):
        candidate = run(root, "rev-parse", "HEAD")
        path = f"specification/plans/fix-authorisations/x/{candidate}/{'a' * 64}.{suffix}"
        tip = self.commit(root, path, "synthetic evidence\n", f"x review: record {suffix}")
        return path, tip

    def install_git_wrappers(self):
        commands = {
            f"git:{verb}": f'python3 "{git_land.__file__}" {verb}' for verb in ("sync", "land")
        }
        seed = self.commit(
            self.primary, "package.json", json.dumps({"scripts": commands}), "register wrappers"
        )
        run(self.session, "merge", "--ff-only", seed)
        run(self.primary, "update-ref", "refs/heads/plan/x", seed)
        return seed

    def registered_from_primary(self, verb, target, *, env=None):
        return subprocess.run(
            ["bun", "run", f"git:{verb}", target, "--worktree", str(self.session)],
            cwd=self.primary,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def history_state(self, *roots):
        return [
            (
                run(root, "rev-parse", "HEAD"),
                run(root, "write-tree"),
                run(root, "status", "--porcelain"),
            )
            for root in roots
        ]

    def test_registered_wrappers_refuse_worktree_relative_grafts(self):
        seed = self.install_git_wrappers()
        local = self.commit(self.session, "specification/local.md", "local\n")
        advanced = self.commit(self.primary, "specification/advanced.md", "advanced\n")
        relative = "fixture.grafts"
        env = {**os.environ, "GIT_GRAFT_FILE": relative}
        graft = self.session / relative
        graft.write_text(f"{run(self.session, 'rev-parse', 'HEAD')} {advanced}\n")
        self.assertFalse((self.primary / relative).exists())
        before = self.history_state(self.primary, self.session)
        refused = self.registered_from_primary("sync", "main", env=env)
        self.assertNotEqual(refused.returncode, 0, refused.stdout)
        self.assertIn(f"with grafts: {graft}", refused.stderr)
        self.assertEqual(self.history_state(self.primary, self.session), before)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), seed)
        graft.unlink()

        run(self.primary, "update-ref", "refs/heads/plan/x", advanced, seed)
        holder = Path(self.temp.name).resolve() / "relative-graft-holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        held_graft = holder / relative
        held_graft.write_text(f"{advanced}\n")
        self.assertEqual(run(self.session, "merge-base", local, advanced), seed)
        before = self.history_state(self.primary, self.session, holder)
        # With no subject evidence and divergent histories, sync would rebase
        # this session if the holder's graft were checked only during publication.
        refused = self.registered_from_primary("land", "plan/x", env=env)
        self.assertNotEqual(refused.returncode, 0, refused.stdout)
        self.assertIn(f"with grafts: {held_graft}", refused.stderr)
        self.assertEqual(self.history_state(self.primary, self.session, holder), before)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), advanced)
        self.assertEqual((self.session / "specification/local.md").read_text(), "local\n")
        self.assertEqual((holder / "specification/advanced.md").read_text(), "advanced\n")
        self.assertFalse((self.session / "specification/advanced.md").exists())

        held_graft.unlink()
        landed = self.registered_from_primary("land", "plan/x", env=env)
        self.assertEqual(landed.returncode, 0, landed.stdout + landed.stderr)
        self.assertEqual(run(holder, "rev-parse", "HEAD"), run(self.session, "rev-parse", "HEAD"))

    def test_registered_wrappers_see_merge_only_deletion_against_excluded_parent(self):
        self.install_git_wrappers()
        evidence, evidence_tip = self.evidence(self.primary)
        target_tip = self.commit(self.primary, "specification/main-later.md", "later\n")
        local_tip = self.commit(self.session, "specification/local.md", "local\n")
        run(self.session, "merge", "-s", "ours", "--no-edit", evidence_tip)
        merged = run(self.session, "rev-parse", "HEAD")
        self.assertEqual(
            run(self.session, "show", "-s", "--format=%P", merged).split(),
            [local_tip, evidence_tip],
        )
        self.assertEqual(run(self.session, "diff", "--name-only", local_tip, merged), "")
        self.assertIn(
            f"D\t{evidence}",
            run(self.session, "diff", "--name-status", evidence_tip, merged).splitlines(),
        )
        before = self.history_state(self.primary, self.session)
        for verb in ("sync", "land"):
            with self.subTest(verb=verb):
                refused = self.registered_from_primary(verb, "main")
                self.assertNotEqual(refused.returncode, 0, refused.stdout)
                self.assertIn("would replay subject exception evidence", refused.stderr)
                self.assertEqual(self.history_state(self.primary, self.session), before)
                self.assertEqual(run(self.primary, "rev-parse", "main"), target_tip)
                self.assertEqual(run(self.session, "rev-parse", f"{merged}^2"), evidence_tip)

    def test_registered_sync_and_land_refuse_replay_even_after_evidence_deletion(self):
        seed = self.install_git_wrappers()
        path, evidence_tip = self.evidence(self.session)
        run(self.session, "rm", "--", path)
        run(self.session, "commit", "-m", "x review: remove evidence in fixture")
        head = run(self.session, "rev-parse", "HEAD")
        advance = self.commit(self.primary, "parallel.txt", "parallel\n")
        run(self.primary, "update-ref", "refs/heads/plan/x", advance, seed)
        parent = run(self.session, "rev-parse", f"{evidence_tip}^")
        index = run(self.session, "write-tree")

        for verb in ("sync", "land"):
            with self.subTest(verb=verb):
                result = subprocess.run(
                    ["bun", "run", f"git:{verb}", "plan/x"],
                    cwd=self.session,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("would replay subject exception evidence", result.stderr)
                self.assertEqual(run(self.session, "rev-parse", "HEAD"), head)
                self.assertEqual(run(self.session, "rev-parse", f"{evidence_tip}^"), parent)
                self.assertEqual(run(self.primary, "rev-parse", "plan/x"), advance)
                self.assertEqual(run(self.session, "write-tree"), index)
                self.assertEqual(run(self.session, "status", "--porcelain"), "")

        fresh = Path(self.temp.name) / "fresh"
        run(self.primary, "worktree", "add", "-b", "session/fresh", str(fresh), advance)
        _, fresh_tip = self.evidence(fresh, "subject-exception-attestation")
        result = subprocess.run(
            ["bun", "run", "git:land", "plan/x"],
            cwd=fresh,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), fresh_tip)
        self.assertEqual(run(fresh, "rev-parse", f"{fresh_tip}^"), advance)
        self.assertEqual(run(self.session, "rev-parse", "HEAD"), head)

    def new_parallel_tip(self):
        old = run(self.primary, "rev-parse", "plan/x")
        # A different tree lets the holds and refs prove the concurrent commit survived.
        scratch = Path(self.temp.name) / "other"
        run(self.primary, "worktree", "add", "-b", "session/other", str(scratch), old)
        advance = self.commit(scratch, "parallel.txt", "parallel\n")
        return old, advance

    def test_target_move_before_post_sync_pin_and_after_precheck(self):
        _, head = self.evidence(self.session)
        old, advance = self.new_parallel_tip()
        sync = git_land.sync

        def advance_after_sync(*args, **kwargs):
            message = sync(*args, **kwargs)
            run(self.primary, "update-ref", "refs/heads/plan/x", advance, old)
            return message

        with mock.patch.object(git_land, "sync", side_effect=advance_after_sync):
            with self.assertRaisesRegex(git_land.Blocked, "advanced before subject exception"):
                git_land.land(self.session, "plan/x")
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), advance)
        self.assertEqual(run(self.session, "rev-parse", "HEAD"), head)

        # Use an independent target to exercise the later comparison failure.
        run(self.primary, "branch", "plan/later", old)
        format_check = git_land.require_formatted

        def advance_after_check(*args, **kwargs):
            format_check(*args, **kwargs)
            run(self.primary, "update-ref", "refs/heads/plan/later", advance, old)

        with mock.patch.object(git_land, "require_formatted", side_effect=advance_after_check):
            with self.assertRaisesRegex(git_land.Blocked, "expected"):
                git_land.land(self.session, "plan/later")
        self.assertEqual(run(self.primary, "rev-parse", "plan/later"), advance)
        self.assertEqual(run(self.session, "rev-parse", "HEAD"), head)

    def test_held_target_race_uses_original_graph_in_actual_merge(self):
        _, head = self.evidence(self.session)
        old, advance = self.new_parallel_tip()
        holder = Path(self.temp.name).resolve() / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        fake = run(
            self.primary, "commit-tree", f"{old}^{{tree}}", "-p", advance, "-m", "substituted"
        )
        run(self.primary, "replace", head, fake)
        self.assertEqual(run(self.primary, "rev-parse", f"{head}^"), advance)

        merge = git_land.git_mutate

        def advance_at_merge(root, *args, **kwargs):
            if root == holder and args == ("merge", "--ff-only", head):
                run(holder, "merge", "--ff-only", advance)
            return merge(root, *args, **kwargs)

        with mock.patch.object(git_land, "git_mutate", side_effect=advance_at_merge):
            with self.assertRaisesRegex(git_land.Blocked, "Could not fast-forward"):
                git_land.land(self.session, "plan/x")
        self.assertEqual(run(holder, "rev-parse", "HEAD"), advance)
        self.assertEqual((holder / "parallel.txt").read_text(), "parallel\n")
        self.assertEqual(run(holder, "--no-replace-objects", "status", "--porcelain"), "")
        self.assertEqual(run(self.session, "--no-replace-objects", "rev-parse", f"{head}^"), old)


class LandTests(Fixture):
    def test_plan_branch_creation_refuses_symlink(self):
        plans = self.primary / "specification/plans"
        plans.mkdir(parents=True)
        (plans / "y.md").symlink_to("../plan.md")
        run(self.primary, "add", "specification/plans/y.md")
        run(self.primary, "commit", "-m", "symlink")
        before = run(self.primary, "rev-parse", "main")
        with self.assertRaisesRegex(git_land.Blocked, "Unsafe tree entry"):
            git_land.create_plan_branch(self.session, "plan/y")
        self.assertEqual(run(self.primary, "rev-parse", "main"), before)
        self.assertFalse((self.session / "specification/plans/y.md").exists())
        self.assertNotEqual(
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.primary),
                    "show-ref",
                    "--verify",
                    "--quiet",
                    "refs/heads/plan/y",
                ]
            ).returncode,
            0,
        )

    def test_plan_branch_creation_refuses_receipt_from_pinned_tree(self):
        plans = self.primary / "specification/plans"
        (plans / "archive").mkdir(parents=True)
        (plans / "x.md").write_text(
            "<!-- plan-archive-receipt: 1 -->\n\n[Archived plan](archive/x.md)\n"
        )
        (plans / "archive/x.md").write_text(
            "# Archived\n\n**Status:** archived | **Updated:** 2026-11-16T00:00:00Z\n**Authors:** Author (Model) | **Created:** 2026-11-16T00:00:00Z\n**Verified by:** Reviewer (Model) | **Verified:** 2026-11-16T00:00:00Z | **Verification:** approved\n**Verified hash:** sha256:"
            + "a" * 64
            + "\n**Implementation verified by:** Closer (Model) | **Implementation verified:** 2026-11-16T00:00:00Z\n\n"
        )
        (plans / "README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n| [x](archive/x.md) | archived | Author (Model) | Reviewer (Model) | x |\n"
        )
        run(self.primary, "add", "specification/plans")
        run(self.primary, "commit", "-m", "archive")
        before = run(self.primary, "rev-parse", "main")
        with self.assertRaisesRegex(git_land.Blocked, "archive/x.md"):
            git_land.create_plan_branch(self.session, "plan/x", base="main")
        self.assertEqual(run(self.primary, "rev-parse", "main"), before)

    def test_spec_commit_lands_on_main_in_primary_checkout(self):
        head = self.commit(self.session, "specification/plan.md", "revised\n")
        self.assertIn("landed 1 commit", git_land.land(self.session, "main"))
        self.assertEqual(run(self.primary, "rev-parse", "main"), head)
        self.assertEqual((self.primary / "specification" / "plan.md").read_text(), "revised\n")

    def test_source_commit_on_main_needs_approval(self):
        self.commit(self.session, "src.txt", "changed\n")
        before = run(self.primary, "rev-parse", "main")
        with self.assertRaisesRegex(git_land.Blocked, "src.txt"):
            git_land.land(self.session, "main")
        self.assertEqual(run(self.primary, "rev-parse", "main"), before)
        self.assertIn("landed", git_land.land(self.session, "main", approved=True))

    def test_unchecked_out_plan_branch_is_updated_by_ref(self):
        git_land.sync(self.session, "plan/x")
        head = self.commit(self.session, "src.txt", "task\n")
        git_land.land(self.session, "plan/x")
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), head)

    def test_plan_branch_held_by_other_worktree_is_fast_forwarded_there(self):
        holder = Path(self.temp.name).resolve() / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        head = self.commit(self.session, "src.txt", "task\n")
        self.assertIn(str(holder), git_land.land(self.session, "plan/x"))
        self.assertEqual(run(holder, "rev-parse", "HEAD"), head)
        self.assertEqual((holder / "src.txt").read_text(), "task\n")

    def test_dirty_holder_overlap_blocks_without_change(self):
        holder = Path(self.temp.name).resolve() / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        (holder / "src.txt").write_text("someone else's edit\n")
        self.commit(self.session, "src.txt", "task\n")
        before = run(self.primary, "rev-parse", "plan/x")
        with self.assertRaisesRegex(git_land.Blocked, "fast-forward"):
            git_land.land(self.session, "plan/x")
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), before)
        self.assertEqual((holder / "src.txt").read_text(), "someone else's edit\n")

    def test_diverged_target_is_rebased_then_landed(self):
        self.commit(self.primary, "specification/other.md", "other\n")
        self.commit(self.session, "specification/plan.md", "revised\n")
        git_land.land(self.session, "main")
        self.assertEqual((self.primary / "specification" / "other.md").read_text(), "other\n")
        self.assertEqual((self.primary / "specification" / "plan.md").read_text(), "revised\n")

    def test_rebase_conflict_aborts_and_blocks(self):
        self.commit(self.primary, "specification/plan.md", "theirs\n")
        mine = self.commit(self.session, "specification/plan.md", "mine\n")
        with self.assertRaisesRegex(git_land.Blocked, "conflicted"):
            git_land.land(self.session, "main")
        self.assertEqual(run(self.session, "rev-parse", "HEAD"), mine)
        self.assertEqual(run(self.session, "status", "--porcelain"), "")

    def test_rebase_conflict_error_keeps_original_and_abort_evidence(self):
        self.commit(self.primary, "specification/plan.md", "theirs\n")
        mine = self.commit(self.session, "specification/plan.md", "mine\n")
        with self.assertRaises(git_land.Blocked) as caught:
            git_land.land(self.session, "main")
        self.assertNotIsInstance(caught.exception, git_land.GitWriteDenied)
        text = str(caught.exception)
        for expected in (
            "conflicted and was aborted",
            "git rebase main",
            f"worktree: {self.session}",
            "could not apply",
            "CONFLICT",
            "git rebase --abort",
            "Abort exit status 0",
        ):
            self.assertIn(expected, text)
        self.assertEqual(run(self.session, "rev-parse", "HEAD"), mine)
        self.assertEqual(run(self.session, "status", "--porcelain"), "")

    def test_dirty_session_blocks(self):
        self.commit(self.session, "specification/plan.md", "revised\n")
        (self.session / "src.txt").write_text("uncommitted\n")
        with self.assertRaisesRegex(git_land.Blocked, "uncommitted"):
            git_land.land(self.session, "main")

    def test_shared_and_detached_heads(self):
        self.assertIn("nothing to land", git_land.land(self.primary, "main"))
        with self.assertRaisesRegex(git_land.Blocked, "shared branch"):
            git_land.land(self.primary, "plan/x")
        with self.assertRaisesRegex(git_land.Blocked, "does not exist"):
            git_land.land(self.session, "plan/missing")
        with self.assertRaisesRegex(git_land.Blocked, "does not exist"):
            git_land.sync(self.session, "plan/missing")
        run(self.primary, "switch", "--detach")
        with self.assertRaisesRegex(git_land.Blocked, "primary checkout"):
            git_land.sync(self.primary, "main")

    def test_detached_linked_worktree_gets_session_branch(self):
        run(self.session, "switch", "--detach")
        report = git_land.sync(self.session, "main")
        self.assertIn("created session branch session/session", report)
        self.assertEqual(git_land.current_branch(self.session), "session/session")
        run(self.session, "switch", "--detach")
        self.assertIn("session/session-2", git_land.sync(self.session, "plan/x"))

    def test_codex_layout_names_branch_after_worktree_id(self):
        codex = Path(self.temp.name).resolve() / "3bba" / "repo"
        run(self.primary, "worktree", "add", "--detach", str(codex), "main")
        head = self.commit(codex, "specification/plan.md", "revised\n")
        report = git_land.land(codex, "main")
        self.assertIn("created session branch session/3bba", report)
        self.assertIn("landed 1 commit", report)
        self.assertEqual(run(self.primary, "rev-parse", "main"), head)

    def test_create_makes_missing_plan_branch_from_main(self):
        self.commit(self.primary, "specification/plans/metrics.md", "plan\n")
        report = git_land.sync(self.session, "plan/metrics", create=True)
        self.assertIn("created plan/metrics at main", report)
        self.assertEqual(
            run(self.primary, "rev-parse", "plan/metrics"), run(self.primary, "rev-parse", "main")
        )
        self.assertIn("rebased claude/session onto plan/metrics", report)
        again = git_land.sync(self.session, "plan/metrics", create=True)
        self.assertNotIn("created", again)

    def test_create_refuses_unknown_plan_and_non_plan_targets(self):
        with self.assertRaisesRegex(git_land.Blocked, "has no specification/plans/typo.md"):
            git_land.sync(self.session, "plan/typo", create=True)
        with self.assertRaisesRegex(git_land.Blocked, "only makes plan/"):
            git_land.sync(self.session, "release", create=True)
        branches = run(self.primary, "branch", "--format=%(refname:short)").split()
        self.assertNotIn("plan/typo", branches)
        self.assertNotIn("release", branches)

    def main_ahead_of_started_plan(self):
        """plan/x has one task commit; main then gains a fix that plan/x lacks."""
        git_land.sync(self.session, "plan/x")
        self.commit(self.session, "src.txt", "task\n", "x T1: task")
        git_land.land(self.session, "plan/x")
        fix = self.commit(self.primary, "specification/fix.md", "fix\n", "fix: on main only")
        return run(self.primary, "rev-parse", "plan/x"), fix

    def session_from_main(self, name="fresh"):
        root = Path(self.temp.name).resolve() / name
        run(self.primary, "worktree", "add", "-b", f"claude/{name}", str(root), "main")
        return root

    def contains(self, root, commit):
        return git_land.ancestor(root, commit, "HEAD")

    def test_sync_onto_plan_leaves_out_main_only_commits(self):
        plan, fix = self.main_ahead_of_started_plan()
        fresh = self.session_from_main()
        report = git_land.sync(fresh, "plan/x")
        self.assertIn("rebased claude/fresh onto plan/x", report)
        self.assertIn("left out 1 commit(s) that are on main but not on plan/x", report)
        self.assertIn(f"{fix[:7]} fix: on main only", report)
        self.assertEqual(run(fresh, "rev-parse", "HEAD"), plan)
        self.assertFalse((fresh / "specification" / "fix.md").exists())
        self.assertIn("nothing to land", git_land.land(fresh, "plan/x"))
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)
        self.assertEqual(run(self.primary, "rev-parse", "main"), fix)

    def test_sync_onto_plan_keeps_own_commits_without_main_only_commits(self):
        plan, fix = self.main_ahead_of_started_plan()
        fresh = self.session_from_main()
        self.commit(fresh, "second.txt", "task two\n", "x T2: second task")
        git_land.sync(fresh, "plan/x")
        self.assertEqual(run(fresh, "rev-parse", "HEAD~1"), plan)
        self.assertEqual(run(fresh, "log", "-1", "--format=%s"), "x T2: second task")
        self.assertFalse(self.contains(fresh, fix))
        self.assertIn("landed 1 commit(s) on plan/x", git_land.land(fresh, "plan/x"))
        subjects = run(self.primary, "log", "--format=%s", f"{plan}..plan/x").splitlines()
        self.assertEqual(subjects, ["x T2: second task"])
        self.assertEqual(run(self.primary, "rev-parse", "main"), fix)

    def test_sync_onto_unstarted_plan_leaves_out_main_commits_it_contains(self):
        plan = run(self.primary, "rev-parse", "plan/x")
        fix = self.commit(self.primary, "specification/fix.md", "fix\n", "fix: on main only")
        fresh = self.session_from_main()
        report = git_land.sync(fresh, "plan/x")
        self.assertNotIn("already contains", report)
        self.assertIn("left out 1 commit(s)", report)
        self.assertEqual(run(fresh, "rev-parse", "HEAD"), plan)
        self.assertIn("nothing to land", git_land.land(fresh, "plan/x"))
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)
        self.assertTrue(git_land.ancestor(self.primary, plan, fix))

    def test_sync_onto_main_and_plan_without_main_only_commits_are_unchanged(self):
        self.commit(self.session, "src.txt", "task\n", "x T1: task")
        report = git_land.sync(self.session, "plan/x").splitlines()
        self.assertEqual(report[0], "OK: claude/session already contains plan/x")
        self.commit(self.primary, "specification/fix.md", "fix\n", "fix: on main only")
        report = git_land.sync(self.session, "main").splitlines()
        self.assertEqual(report[0], "OK: rebased claude/session onto main")
        self.assertNotIn("left out", "\n".join(report))

    def test_sync_refuses_history_that_cannot_be_split(self):
        plan, fix = self.main_ahead_of_started_plan()
        fresh = self.session_from_main()
        run(fresh, "merge", "--no-edit", "plan/x")
        self.commit(fresh, "specification/own.md", "own\n", "x T2: own")
        head = run(fresh, "rev-parse", "HEAD")
        with self.assertRaisesRegex(git_land.Blocked, "cannot be split") as caught:
            git_land.sync(fresh, "plan/x")
        self.assertIn(f"{fix[:7]} fix: on main only", str(caught.exception))
        self.assertEqual(run(fresh, "rev-parse", "HEAD"), head)
        self.assertEqual(run(fresh, "status", "--porcelain"), "")
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_release_frees_shared_branch(self):
        run(self.session, "switch", "plan/x")
        self.assertEqual(git_land.holders(self.primary)["plan/x"], self.session)
        self.assertIn("released plan/x", git_land.release(self.session))
        self.assertNotIn("plan/x", git_land.holders(self.primary))
        self.assertIn("stays on main", git_land.release(self.primary))
        self.assertIn("plan/x: not checked out", git_land.status(self.primary))

    def worktree(self, name, under=".worktrees"):
        path = self.primary / under / name
        run(self.primary, "worktree", "add", "-b", f"claude/{name}", str(path), "main")
        return path

    def age(self, path, hours):
        """Make a worktree look untouched for HOURS (root, HEAD, index and HEAD reflog)."""
        when = time.time() - hours * 3600
        gitdir = Path(run(path, "rev-parse", "--absolute-git-dir"))
        for target in (path, gitdir / "HEAD", gitdir / "index", gitdir / "logs" / "HEAD"):
            if target.exists():
                os.utime(target, (when, when))

    def branches(self):
        return run(self.primary, "branch", "--format=%(refname:short)").split()

    def test_tidy_removes_only_finished_merged_clean_worktrees(self):
        done, dirty, open_ = self.worktree("done"), self.worktree("dirty"), self.worktree("open")
        (dirty / "src.txt").write_text("wip\n")
        self.commit(open_, "src.txt", "unlanded\n")
        (self.primary / ".git" / "info" / "exclude").write_text("scratch/\n")
        (done / "scratch").mkdir()
        (done / "scratch" / "notes.txt").write_text("ignored\n")
        run(self.primary, "branch", "claude/orphan", "main")
        for path in (done, dirty, open_):
            self.age(path, 72)
        report = git_land.tidy(self.session)
        self.assertIn(f"remove worktree {done}: idle 3.0d; deletes 1 ignored path(s)", report)
        self.assertIn(f"keep {dirty}: uncommitted changes", report)
        self.assertIn(f"keep {open_}: unmerged commits", report)
        self.assertIn("Dry run saved", report)
        self.assertTrue(done.exists())
        applied = git_land.tidy(self.session, apply=True)
        self.assertIn("restore with `git branch claude/orphan", applied)
        self.assertFalse(done.exists())
        self.assertTrue((dirty / "src.txt").exists())
        self.assertTrue(open_.exists())
        branches = self.branches()
        self.assertNotIn("claude/done", branches)
        self.assertNotIn("claude/orphan", branches)
        for kept in (
            "claude/dirty",
            "claude/open",
            "plan/x",
            "claude/session",
        ):  # calling worktree is never removed
            self.assertIn(kept, branches)
        self.assertTrue(self.primary.exists() and self.session.exists())
        self.assertFalse((self.primary / ".git" / git_land.TIDY_PLAN).exists())

    def test_tidy_keeps_fresh_worktree_at_target_tip(self):
        fresh = self.worktree("fresh")  # merged and clean, but a session has just started in it
        run(self.primary, "branch", "claude/orphan", "main")
        report = git_land.tidy(self.session)
        self.assertIn(f"keep {fresh}: active", report)
        self.assertNotIn(f"remove worktree {fresh}", report)
        git_land.tidy(self.session, apply=True)
        self.assertTrue(fresh.exists())
        self.assertIn("claude/fresh", self.branches())

    def test_final_land_marks_worktree_finished_until_new_commits(self):
        final = self.worktree("final")
        self.commit(final, "specification/plan.md", "revised\n")
        self.assertIn("marked this worktree finished", git_land.land(final, "main", final=True))
        self.assertIn(f"keep {final}: final land", git_land.tidy(self.session))
        later = time.time() + 2 * 3600
        self.assertIn(
            f"remove worktree {final}: final land", git_land.tidy(self.session, now=later)
        )
        self.commit(final, "specification/plan.md", "more\n")
        git_land.land(final, "main")
        self.assertIn(f"keep {final}: active", git_land.tidy(self.session, now=later))
        self.assertIn("never tidied", git_land.mark_done(self.primary))

    def test_tidy_only_reports_harness_worktrees_by_default(self):
        app = self.worktree("app", under=".claude/worktrees")
        self.age(app, 72)
        report = git_land.tidy(self.session)
        self.assertIn(f"harness {app}: idle 3.0d; owned by the Claude app", report)
        self.assertNotIn(f"remove worktree {app}", report)
        self.assertIn(f"remove worktree {app}", git_land.tidy(self.session, include_harness=True))
        git_land.tidy(self.session, apply=True, include_harness=True)
        self.assertFalse(app.exists())
        self.assertNotIn("claude/app", self.branches())

    def test_tidy_apply_acts_only_on_unchanged_dry_run_items(self):
        with self.assertRaisesRegex(git_land.Blocked, "No saved dry run"):
            git_land.tidy(self.session, apply=True)
        changed = self.worktree("changed")
        self.age(changed, 72)
        self.assertIn(f"remove worktree {changed}", git_land.tidy(self.session))
        self.commit(changed, "specification/plan.md", "revised\n")
        git_land.land(changed, "main")
        newcomer = self.worktree("newcomer")
        self.age(newcomer, 72)
        report = git_land.tidy(self.session, apply=True)
        self.assertIn(f"skip {changed}: changed since the dry run", report)
        self.assertIn(f"skip {newcomer}: not in the saved dry run", report)
        self.assertTrue(changed.exists() and newcomer.exists())
        self.assertIn("claude/changed", self.branches())

    def plans_file(self, path):
        return Path(run(path, "rev-parse", "--absolute-git-dir")) / git_land.PLANS_MARKER

    def test_sync_and_land_record_plan_attribution(self):
        w = self.worktree("w")
        self.commit(w, "specification/a.txt", "a\n", "x plan: a")
        git_land.sync_command(w, "plan/x")
        self.assertEqual(self.plans_file(w).read_text(), "x\n")
        self.commit(w, "specification/b.txt", "b\n", "y T1: b")
        self.commit(w, "specification/c.txt", "c\n", "not a plan subject")
        self.plans_file(w).write_text("z\nnot a slug!\n")
        output = git_land.land(w, "main", approved=True)
        self.assertNotIn("NOTE", output)
        self.assertEqual(self.plans_file(w).read_text(), "x\ny\nz\n")
        self.commit(w, "specification/d.txt", "d\n", "q T2: d")
        git_land.land(w, "plan/x")
        self.assertEqual(self.plans_file(w).read_text(), "x\ny\nz\n")
        self.assertIsNone(git_land.record_plans(self.primary, {"x"}))
        self.assertFalse((self.primary / ".git" / git_land.PLANS_MARKER).exists())

    def test_unwritable_attribution_never_blocks(self):
        w = self.worktree("w")
        self.plans_file(w).mkdir()
        output = git_land.sync_command(w, "plan/x")
        self.assertIn("NOTE: could not record plan attribution in", output)
        self.assertIn("tidy will fall back to commit history", output)
        self.commit(w, "specification/a.txt", "a\n", "x plan: a")
        output = git_land.land(w, "plan/x")
        self.assertIn("OK: landed 1 commit(s)", output)
        self.assertIn("NOTE: could not record plan attribution", output)
        self.assertNotIn("BLOCKED:", output)

    def test_attribution_falls_back_to_own_commits_only(self):
        w = self.worktree("w")
        self.commit(w, "src.txt", "one\n", "x T1: one")
        self.commit(w, "src.txt", "two\n", "unrelated subject")
        self.assertEqual(git_land.plan_attribution(w), {"x"})
        run(self.primary, "branch", "named", self.commit(self.primary, "n.txt", "n\n", "y T1: n"))
        run(self.primary, "reset", "--hard", "HEAD~1")
        idle = self.primary / ".worktrees" / "idle"
        run(self.primary, "worktree", "add", str(idle), "named")
        self.assertEqual(git_land.plan_attribution(idle), set())

    def test_first_attribution_write_keeps_reflog_slugs(self):
        w = self.worktree("w")
        self.commit(w, "src.txt", "one\n", "x T1: one")
        self.assertFalse(self.plans_file(w).exists())
        run(self.primary, "branch", "plan/y", "main")
        git_land.sync_command(w, "plan/y")
        self.assertEqual(self.plans_file(w).read_text(), "x\ny\n")

    def test_workflow_ownership_widens_to_temporary_and_subagent_worktrees(self):
        scratch = Path(self.temp.name) / "scratch"
        scratch.mkdir()
        scratch = scratch.resolve()
        temporary = scratch / "t"
        outside = Path(self.temp.name).resolve() / "outside"
        run(self.primary, "worktree", "add", "-b", "claude/t", str(temporary), "main")
        run(self.primary, "worktree", "add", "-b", "claude/outside", str(outside), "main")
        apps = self.primary / ".claude" / "worktrees"
        subagent, app = apps / "agent-a1", apps / "app"
        run(self.primary, "worktree", "add", "-b", "worktree-agent-a1", str(subagent), "main")
        run(self.primary, "worktree", "add", "-b", "claude/app", str(app), "main")
        wrong_branch = apps / "agent-b2"
        run(self.primary, "worktree", "add", "-b", "claude/agent-b2", str(wrong_branch), "main")
        detached = apps / "agent-c3"
        run(self.primary, "worktree", "add", "--detach", str(detached), "main")
        other_branch = apps / "agent-d4"
        run(self.primary, "worktree", "add", "-b", "worktree-agent-e5", str(other_branch), "main")
        everything = (temporary, outside, subagent, app, wrong_branch, detached, other_branch)
        for path in everything:
            self.age(path, 72)
        with mock.patch.object(git_land, "_temp_roots", return_value=[scratch]):
            report = git_land.tidy(self.session)
        self.assertIn(f"remove worktree {temporary}:", report)
        self.assertIn(f"remove worktree {subagent}:", report)
        self.assertIn(f"harness {outside}: idle 3.0d; owned by another tool", report)
        for path in (app, wrong_branch, detached, other_branch):
            self.assertIn(f"harness {path.resolve()}: idle 3.0d; owned by the Claude app", report)

    def test_sync_notes_worktrees_outside_supported_locations(self):
        scratch = Path(self.temp.name) / "scratch"
        scratch.mkdir()
        scratch = scratch.resolve()
        outside = Path(self.temp.name) / "outside"
        run(self.primary, "worktree", "add", "-b", "claude/outside", str(outside), "main")
        inside = self.worktree("inside")
        app = self.worktree("app", under=".claude/worktrees")
        temporary = scratch / "t"
        run(self.primary, "worktree", "add", "-b", "claude/t", str(temporary), "main")
        with mock.patch.object(git_land, "_temp_roots", return_value=[scratch]):
            note = "NOTE: git:tidy only reports this worktree"
            report = git_land.sync(outside, "main")
            self.assertEqual(report.count(note), 1)
            self.assertTrue(report.startswith("OK: claude/outside already contains main"))
            for path in (inside, app, temporary):
                self.assertNotIn(note, git_land.sync(path, "main"))
            self.commit(outside, "src.txt", "outside\n", "change")
            landed = git_land.land(outside, "plan/x")
        lines = landed.splitlines()
        self.assertEqual(landed.count(note), 1)
        self.assertLess(
            next(i for i, l in enumerate(lines) if l.startswith(note)),
            next(i for i, l in enumerate(lines) if l.startswith("OK: landed")),
        )

    def test_cli_exit_codes(self):
        old = os.getcwd()
        os.chdir(self.session)
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                self.assertEqual(git_land.main(["status"]), 0)
                self.assertEqual(git_land.main(["land", "plan/missing"]), 1)
            self.assertIn("BLOCKED:", err.getvalue())
        finally:
            os.chdir(old)


class PlanFixture(Fixture):
    """A repository whose `main` holds the approved, ready plan `x`."""

    def plan_text(self, template):
        return template

    def setUp(self):
        super().setUp()
        from test_task_gate import PLAN_TEMPLATE, review_gate

        self.review = review_gate
        draft = Path(self.temp.name) / "draft.md"
        draft.write_text(self.plan_text(PLAN_TEMPLATE))
        review_gate.record(draft, "submit", "Codex", "GPT-6.1 Sol High", "")
        review_gate.record(draft, "approve", "Claude Code", "Claude Opus 5.5 Extra", "Approved")
        plans = self.primary / "specification/plans"
        plans.mkdir(parents=True)
        (plans / "x.md").write_text(draft.read_text())
        info = review_gate.metadata(draft.read_text())
        (plans / "README.md").write_text(
            "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"
            + f"| [x](x.md) | ready | {info['creator']} | {info['verifier']} | x |\n"
        )
        run(self.primary, "add", "--", "specification/plans/x.md", "specification/plans/README.md")
        run(self.primary, "commit", "-m", "seed approved plan")
        run(self.session, "merge", "--ff-only", "main")
        run(self.primary, "branch", "-f", "plan/x", "main")


class PinnedTests(PlanFixture):
    def sidecar_plan(self, status="ready"):
        import plan_history

        path = self.session / "specification/plans/x.md"
        text = path.read_text()
        if status != "ready":
            text = self.review.substitute_metadata(text, status=status)
            index = path.parent / "README.md"
            index.write_text(index.read_text().replace("| ready |", f"| {status} |"))
        before, sections = text.split("## Plan review history", 1)
        review, log = sections.split("## Implementation and verification log", 1)
        lines = before.splitlines(keepends=True)
        lines.insert(8, "**History:** [history/x.md](history/x.md)\n\n")
        path.write_text("".join(lines))
        sidecar = path.parent / "history/x.md"
        sidecar.parent.mkdir(exist_ok=True)
        sidecar.write_text(
            "# History: x\n\n**Plan:** [../x.md](../x.md)\n\n"
            + "## Implementation and verification log"
            + log
            + "\n## Plan review history"
            + review
            + "\n## Change log\n| When (UTC) | Change | Reason |\n| --- | --- | --- |\n"
        )
        combined, history = plan_history.combine(path, path.read_text(), sidecar.read_text())
        self.assertEqual(plan_history.sidecar_errors(path, path.read_text(), history), [])
        self.assertEqual(
            self.review.check(combined, require_ready=True),
            self.review.check(text, require_ready=True),
        )
        run(self.session, "add", "--", "specification/plans")
        run(self.session, "commit", "-m", "x T1: sidecar")
        plan = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", plan)
        return plan

    def assert_sidecar_refresh(self, status):
        plan = self.sidecar_plan(status)
        main = self.commit(self.primary, "main-only.txt", "main\n")
        refresh = Path(self.temp.name) / "refresh-sidecar"
        run(self.primary, "worktree", "add", "-b", "session/sidecar", str(refresh), "main")
        result = self.refresh(refresh, plan, main)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        merged = run(self.primary, "rev-parse", "plan/x")
        self.assertEqual(
            run(self.primary, "rev-list", "--parents", "-n", "1", merged).split()[1:], [plan, main]
        )
        for path in (
            "specification/plans/x.md",
            "specification/plans/history/x.md",
            "specification/plans/README.md",
        ):
            self.assertEqual(
                run(self.primary, "rev-parse", f"{merged}:{path}"),
                run(self.primary, "rev-parse", f"{plan}:{path}"),
            )
        self.assertEqual(run(refresh, "rev-parse", "HEAD"), main)
        self.assertFalse((refresh / "specification/plans/history/x.md").exists())

    def test_ready_sidecar_refresh(self):
        self.assert_sidecar_refresh("ready")

    def test_implemented_sidecar_refresh(self):
        self.assert_sidecar_refresh("implemented")

    def test_sidecar_invalid_pinned_blob_refused(self):
        plan = self.sidecar_plan()
        path = self.session / "specification/plans/history/x.md"
        path.write_text(
            path.read_text().replace("[../x.md](../x.md)", "[../wrong.md](../wrong.md)")
        )
        run(self.session, "add", "--", "specification/plans/history/x.md")
        run(self.session, "commit", "-m", "invalid history")
        bad = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", bad, plan)
        main = run(self.primary, "rev-parse", "main")
        refresh = Path(self.temp.name) / "refresh-invalid"
        run(self.primary, "worktree", "add", "-b", "session/invalid", str(refresh), "main")
        result = self.refresh(refresh, bad, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("back-link", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), bad)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

    def test_sidecar_line_endings_drift_refused(self):
        plan = self.sidecar_plan()
        run(self.primary, "config", "core.autocrlf", "false")
        run(self.primary, "merge", "--ff-only", plan)
        history = self.primary / "specification/plans/history/x.md"
        history.write_bytes(history.read_bytes().replace(b"\n", b"\r\n"))
        run(self.primary, "add", "--", "specification/plans/history/x.md")
        run(self.primary, "commit", "-m", "change history line endings")
        main = run(self.primary, "rev-parse", "main")
        refresh = Path(self.temp.name) / "refresh-drift"
        run(self.primary, "worktree", "add", "-b", "session/drift", str(refresh), "main")
        result = self.refresh(refresh, plan, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("change the pinned plan", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

    def test_broken_archived_sidecar_refuses_publication(self):
        candidate, main = self.archive_candidate(sidecar=True)
        history = self.session / "specification/plans/archive/history/x.md"
        bad = self.commit(
            self.session,
            "specification/plans/archive/history/x.md",
            history.read_text().replace("[../x.md](../x.md)", "[../bad.md](../bad.md)"),
        )
        run(self.primary, "update-ref", "refs/heads/plan/x", bad, candidate)
        result = self.publish(bad, main, "primary")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("back-link", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

    def test_archived_sidecar_approval_evidence(self):
        candidate, main = self.archive_candidate(sidecar=True, receipt=True)
        name = "specification/plans/archive/history/x.md"
        history = self.session / name
        valid = history.read_text()
        self.assertIn("| approved |", valid)
        invalid = valid.replace("| approved |", "| rejected |")
        bad = self.commit(self.session, name, invalid)
        run(self.primary, "update-ref", "refs/heads/plan/x", bad, candidate)
        result = self.publish(bad, main, "primary")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(name, result.stderr)
        self.assertIn("independent-review record", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), bad)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

        rows = invalid.splitlines(keepends=True)
        missing = "".join(line for line in rows if "| rejected |" not in line)
        missing_oid = self.commit(self.session, name, missing)
        run(self.primary, "update-ref", "refs/heads/plan/x", missing_oid, bad)
        result = self.publish(missing_oid, main, "primary")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(name, result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), missing_oid)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

        reviewer = self.review.metadata(
            (self.session / "specification/plans/archive/x.md").read_text()
        )["verifier"]
        self.assertIn(reviewer, valid)
        wrong_reviewer = valid.replace(reviewer, "Other Reviewer (Other Model)")
        wrong_oid = self.commit(self.session, name, wrong_reviewer)
        run(self.primary, "update-ref", "refs/heads/plan/x", wrong_oid, missing_oid)
        result = self.publish(wrong_oid, main, "primary")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(name, result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), wrong_oid)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

        migrated = valid.replace("| approved |", "| migrated |")
        # Migration may record a different time from the original approval stamp.
        row = next(line for line in migrated.splitlines() if "| migrated |" in line)
        migrated = migrated.replace(
            row, row.replace(row.split("|")[1].strip(), "2026-01-01T00:00:00Z", 1)
        )
        migrated_oid = self.commit(self.session, name, migrated)
        run(self.primary, "update-ref", "refs/heads/plan/x", migrated_oid, wrong_oid)
        result = self.publish(migrated_oid, main, "primary")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "main"), migrated_oid)

    def test_missing_pinned_history_cannot_use_local_substitute(self):
        plan = self.sidecar_plan()
        history = self.session / "specification/plans/history/x.md"
        valid = history.read_text()
        run(self.session, "rm", "--", "specification/plans/history/x.md")
        run(self.session, "commit", "-m", "remove history")
        bad = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", bad, plan)
        main = run(self.primary, "rev-parse", "main")
        refresh = Path(self.temp.name) / "refresh-missing"
        run(self.primary, "worktree", "add", "-b", "session/missing", str(refresh), "main")
        substitute = refresh / "specification/plans/history/x.md"
        substitute.parent.mkdir()
        substitute.write_text(valid)
        result = self.refresh(refresh, bad, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), bad)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

    def test_unsafe_history_and_invalid_approval_refused(self):
        plan = self.sidecar_plan()
        history = self.session / "specification/plans/history/x.md"
        valid = history.read_text()
        history.unlink()
        history.symlink_to("../x.md")
        run(self.session, "add", "--", "specification/plans/history/x.md")
        run(self.session, "commit", "-m", "unsafe history")
        unsafe = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", unsafe, plan)
        main = run(self.primary, "rev-parse", "main")
        refresh = Path(self.temp.name) / "refresh-unsafe"
        run(self.primary, "worktree", "add", "-b", "session/unsafe", str(refresh), "main")
        result = self.refresh(refresh, unsafe, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsafe tree entry", result.stderr)
        history.unlink()
        history.write_text(valid.replace("| approved |", "| rejected |"))
        run(self.session, "add", "--", "specification/plans/history/x.md")
        run(self.session, "commit", "-m", "invalid approval")
        invalid = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", invalid, unsafe)
        result = self.refresh(refresh, invalid, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), invalid)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

    def cli(self, root, *args):
        return subprocess.run(
            [sys.executable, str(Path(git_land.__file__).resolve()), *args],
            cwd=root,
            capture_output=True,
            text=True,
        )

    def diverge(self):
        old = run(self.primary, "rev-parse", "plan/x")
        plan = self.commit(self.session, "src.txt", "plan work\n", "x T1: work")
        run(self.primary, "update-ref", "refs/heads/plan/x", plan, old)
        main = self.commit(self.primary, "main-only.txt", "main work\n", "main work")
        refresh = Path(self.temp.name) / "refresh"
        run(self.primary, "worktree", "add", "-b", "session/refresh", str(refresh), "main")
        return refresh, plan, main

    def refresh(self, root, plan, main):
        return self.cli(
            root,
            "sync",
            "plan/x",
            "--refresh-from-main",
            "--maintainer-approved",
            "--expect-plan",
            plan,
            "--expect-main",
            main,
        )

    def test_refresh_refuses_symlink_archive_counterpart(self):
        archive = self.primary / "specification/plans/archive"
        archive.mkdir()
        (archive / "x.md").symlink_to("../x.md")
        run(self.primary, "add", "specification/plans/archive/x.md")
        run(self.primary, "commit", "-m", "unsafe archive")
        plan = run(self.primary, "rev-parse", "plan/x")
        main = run(self.primary, "rev-parse", "main")
        run(self.session, "merge", "--ff-only", "main")
        before = (self.session / "specification/plans/x.md").read_bytes()
        result = self.refresh(self.session, plan, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsafe tree entry", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)
        self.assertEqual((self.session / "specification/plans/x.md").read_bytes(), before)

    def archive_candidate(self, sidecar=False, receipt=False):
        if sidecar:
            self.sidecar_plan()
        refresh, old_plan, main = self.diverge()
        result = self.refresh(refresh, old_plan, main)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        merged = run(self.primary, "rev-parse", "plan/x")
        self.assertEqual(
            run(self.primary, "rev-list", "--parents", "-n", "1", merged).split()[1:],
            [old_plan, main],
        )
        self.assertEqual(run(refresh, "rev-parse", "HEAD"), main)
        self.assertIn("rebased", git_land.sync(self.session, "plan/x"))
        path = self.session / "specification/plans/x.md"
        text = self.review.substitute_metadata(path.read_text(), status="archived")
        text = text.replace(
            "**Implementation verified by:** — | **Implementation verified:** —",
            "**Implementation verified by:** Closer (Model) | **Implementation verified:** 2026-11-16T00:00:00Z",
        )
        archive = path.parent / "archive"
        archive.mkdir()
        path.rename(archive / path.name)
        (archive / path.name).write_text(text)
        if sidecar:
            (archive / "history").mkdir()
            (path.parent / "history/x.md").rename(archive / "history/x.md")
        if receipt:
            path.write_text("<!-- plan-archive-receipt: 1 -->\n\n[Archived plan](archive/x.md)\n")
        index = path.parent / "README.md"
        index.write_text(
            index.read_text()
            .replace("(x.md)", "(archive/x.md)")
            .replace("| ready |", "| archived |")
        )
        run(
            self.session,
            "add",
            "--",
            "specification/plans/x.md",
            "specification/plans/archive/x.md",
            "specification/plans/README.md",
        )
        if sidecar:
            run(
                self.session,
                "add",
                "--",
                "specification/plans/history/x.md",
                "specification/plans/archive/history/x.md",
            )
        run(self.session, "commit", "-m", "x closure: archive")
        candidate = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", candidate, merged)
        return candidate, main

    def test_sidecar_primary_publication(self):
        candidate, main = self.archive_candidate(sidecar=True, receipt=True)
        result = self.publish(candidate, main, "primary")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for path in (
            "specification/plans/archive/x.md",
            "specification/plans/archive/history/x.md",
        ):
            self.assertEqual((self.primary / path).read_bytes(), (self.session / path).read_bytes())

    def test_sidecar_unheld_publication(self):
        candidate, main = self.archive_candidate(sidecar=True)
        run(self.primary, "switch", "--detach")
        result = self.publish(candidate, main, "unheld")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for path in (
            "specification/plans/archive/x.md",
            "specification/plans/archive/history/x.md",
        ):
            self.assertEqual(
                run(self.primary, "rev-parse", f"main:{path}"),
                run(self.primary, "rev-parse", f"{candidate}:{path}"),
            )

    def publish(self, candidate, main, mode):
        return self.cli(
            self.session,
            "land",
            "main",
            "--maintainer-approved",
            "--ff-only",
            "--from-plan",
            "plan/x",
            "--expect-plan",
            candidate,
            "--expect-main",
            main,
            "--expect-main-holder",
            mode,
        )

    def test_refresh_and_primary_publication_preserve_history(self):
        candidate, main = self.archive_candidate()
        unrelated = self.primary / "unrelated.txt"
        unrelated.write_text("keep me\n")
        result = self.publish(candidate, main, "primary")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "main"), candidate)
        self.assertEqual(run(self.primary, "rev-parse", "HEAD"), candidate)
        self.assertEqual(unrelated.read_text(), "keep me\n")
        self.assertEqual(
            (self.primary / "specification/plans/archive/x.md").read_bytes(),
            (self.session / "specification/plans/archive/x.md").read_bytes(),
        )

    def archive_with_subject_evidence(self):
        self.sidecar_plan()
        relative_plan = "specification/plans/x.md"
        plan = self.session / relative_plan
        plan.write_text(
            plan.read_text()
            .replace("- **Progress:** [ ] Not started", "- **Progress:** [x] Complete")
            .replace("- [ ] ", "- [x] ")
        )
        scripts = Path(git_land.__file__).resolve().parents[2]
        close_script = scripts / "verify-implementation/scripts/close_plan.py"
        self.commit(self.session, ".gitignore", "/.agent-workflow/\n", "x plan: ignore local state")
        self.commit(
            self.session,
            "package.json",
            json.dumps({"scripts": {"plans:close": f'python3 "{close_script}"'}}),
            "x plan: register the closure wrapper",
        )
        result = subprocess.run(
            [
                sys.executable,
                str(scripts / "implement/scripts/task_gate.py"),
                relative_plan,
                "--mark-implemented",
                "--agent",
                "Fixture Builder",
                "--model",
                "Model",
            ],
            cwd=self.session,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        run(self.session, "add", "--", "specification/plans")
        run(self.session, "commit", "-m", "x T2: complete both fixture tasks")
        candidate = self.commit(
            self.session,
            "src.txt",
            "approved fixture implementation\n",
            "fix: old subject for approved work",
        )
        main = run(self.primary, "rev-parse", "refs/heads/main")
        fingerprint = self.review.metadata(plan.read_text())["digest"]

        def close_cli(worktree, command, *args):
            result = subprocess.run(
                ["bun", "run", "plans:close", command, relative_plan, *args],
                cwd=worktree,
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.stdout

        def commit_evidence(worktree, output, label, subject):
            path = output.split(f"{label}: ", 1)[1].splitlines()[0]
            run(worktree, "add", "--", path)
            run(worktree, "commit", "-m", subject)
            return path, run(worktree, "rev-parse", "HEAD")

        record, decision_tip = commit_evidence(
            self.session,
            close_cli(
                self.session,
                "record-subject-exception",
                "--commit",
                candidate,
                "--expect-main",
                main,
                "--expect-plan-hash",
                fingerprint,
                "--maintainer",
                "Fixture Maintainer",
                "--scope",
                "T1:1=src.txt",
                "--contributor",
                "Fixture",
                "--contributor-session",
                run(self.session, "symbolic-ref", "HEAD"),
                "--reason",
                "The full fixture implementation is covered by T1:1",
            ),
            "RECORDED",
            "x review: record subject exception",
        )
        self.assertIn("landed", git_land.land(self.session, "plan/x"))

        def attest(worktree, branch, at):
            run(self.primary, "worktree", "add", "-b", branch, str(worktree), at)
            past = run(worktree, "rev-parse", f"{candidate}^")
            run(worktree, "--no-replace-objects", "diff", "--check", past, candidate)
            return commit_evidence(
                worktree,
                close_cli(
                    worktree,
                    "attest-subject-exception",
                    "--commit",
                    candidate,
                    "--approval",
                    Path(record).stem,
                    "--expect-checked-head",
                    at,
                    "--agent",
                    "Independent Reviewer",
                    "--model",
                    "Model",
                    "--session",
                    run(worktree, "symbolic-ref", "HEAD"),
                    "--independence",
                    "Verifier used a separate session and reviewed contributor attribution",
                    "--scope-evidence",
                    "Every hunk in src.txt is covered by T1:1",
                    "--command",
                    f"git --no-replace-objects diff --check {past} {candidate}",
                    "--evidence",
                    "Focused diff check passed",
                ),
                "ATTESTED",
                "x review: attest subject exception",
            )

        stale = Path(self.temp.name).resolve() / "stale-evidence"
        _, stale_tip = attest(stale, "session/stale-evidence", decision_tip)
        advance = self.commit(
            self.session,
            "specification/parallel.md",
            "parallel review\n",
            "x review: advance the plan before attestation lands",
        )
        git_land.land(self.session, "plan/x")
        with self.assertRaisesRegex(git_land.Blocked, "would replay subject exception evidence"):
            git_land.land(stale, "plan/x")
        self.assertEqual(run(stale, "rev-parse", "HEAD"), stale_tip)
        self.assertEqual(run(stale, "rev-parse", f"{stale_tip}^"), decision_tip)

        fresh = Path(self.temp.name).resolve() / "fresh-evidence"
        attestation, attestation_tip = attest(fresh, "session/fresh-evidence", advance)
        self.assertIn("landed", git_land.land(fresh, "plan/x"))
        self.assertEqual(run(fresh, "rev-parse", f"{attestation_tip}^"), advance)
        self.assertIn("PASS", close_cli(fresh, "check"))
        self.assertIn(
            "ARCHIVED",
            close_cli(
                fresh,
                "close",
                "--agent",
                "Independent Reviewer",
                "--model",
                "Model",
                "--summary",
                "Verified exact scope and evidence",
            ),
        )
        run(
            fresh,
            "add",
            "--",
            "specification/plans/x.md",
            "specification/plans/history/x.md",
            "specification/plans/archive/x.md",
            "specification/plans/archive/history/x.md",
            "specification/plans/README.md",
        )
        run(fresh, "commit", "-m", "x closure: archive real validated evidence")
        self.assertIn("landed", git_land.land(fresh, "plan/x"))
        return run(fresh, "rev-parse", "HEAD"), {record: decision_tip, attestation: attestation_tip}

    def test_archived_subject_evidence_survives_moved_main_and_pinned_publication(self):
        archived, origins = self.archive_with_subject_evidence()
        evidence = git_land.subject_evidence_tree(self.session, archived, "plan/x")
        self.assertEqual(len(evidence), 2)
        parents = {
            origin: run(self.session, "rev-parse", f"{origin}^") for origin in origins.values()
        }
        main = self.commit(self.primary, "later.txt", "main advanced after closure\n")
        refresh = Path(self.temp.name) / "archived-refresh"
        run(self.primary, "worktree", "add", "-b", "session/archived-refresh", str(refresh), main)
        result = self.refresh(refresh, archived, main)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        candidate = run(self.primary, "rev-parse", "plan/x")
        self.assertEqual(
            run(self.primary, "rev-list", "--parents", "-n", "1", candidate).split()[1:],
            [archived, main],
        )
        self.assertEqual(
            git_land.subject_evidence_tree(self.session, candidate, "plan/x"), evidence
        )
        git_land.sync(self.session, "plan/x")
        refused = self.cli(
            self.session,
            "land",
            "main",
            "--ff-only",
            "--from-plan",
            "plan/x",
            "--expect-plan",
            candidate,
            "--expect-main",
            main,
            "--expect-main-holder",
            "primary",
        )
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("maintainer approval", refused.stderr)
        passed = self.publish(candidate, main, "primary")
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "main"), candidate)
        for path, origin in origins.items():
            run(self.primary, "merge-base", "--is-ancestor", origin, candidate)
            self.assertEqual(run(self.primary, "rev-parse", f"{origin}^"), parents[origin])
            self.assertEqual(
                run(self.primary, "rev-parse", f"main:{path}"),
                run(self.primary, "rev-parse", f"{origin}:{path}"),
            )
        for path in (
            "specification/plans/archive/x.md",
            "specification/plans/archive/history/x.md",
            "specification/plans/README.md",
        ):
            self.assertEqual(
                run(self.primary, "rev-parse", f"main:{path}"),
                run(self.primary, "rev-parse", f"{archived}:{path}"),
            )

    def test_unheld_publication_and_stale_pin_refusals(self):
        candidate, main = self.archive_candidate()
        run(self.primary, "switch", "--detach")
        result = self.publish(candidate, main, "unheld")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "main"), candidate)

    def test_stale_main_and_held_plan_refuse_without_mutation(self):
        refresh, plan, main = self.diverge()
        holder = Path(self.temp.name) / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        result = self.refresh(refresh, plan, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("held", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)
        run(holder, "switch", "--detach")
        self.commit(self.primary, "later.txt", "later\n", "later")
        result = self.refresh(refresh, plan, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Pinned refs moved", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_refresh_noop_fast_forward_and_invalid_inputs(self):
        pin = run(self.primary, "rev-parse", "main")
        result = self.refresh(self.session, pin, pin)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("NOOP", result.stdout)
        main = self.commit(self.primary, "new.txt", "new\n", "main work")
        run(self.session, "merge", "--ff-only", "main")
        result = self.refresh(self.session, pin, main)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), main)
        for args in (
            ("sync", "plan/x", "--refresh-from-main", "--expect-plan", main, "--expect-main", main),
            (
                "sync",
                "plan/x",
                "--refresh-from-main",
                "--maintainer-approved",
                "--expect-plan",
                "bad",
                "--expect-main",
                main,
            ),
            (
                "sync",
                "plan/x",
                "--refresh-from-main",
                "--create",
                "--maintainer-approved",
                "--expect-plan",
                main,
                "--expect-main",
                main,
            ),
        ):
            result = self.cli(self.session, *args)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(run(self.primary, "rev-parse", "plan/x"), main)
        (self.session / "src.txt").write_text("dirty\n")
        self.assertNotEqual(self.refresh(self.session, main, main).returncode, 0)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), main)

    def test_refresh_rejects_plan_drift_and_merge_conflicts(self):
        refresh, plan, _ = self.diverge()
        path = self.primary / "specification/plans/x.md"
        self.commit(
            self.primary,
            "specification/plans/x.md",
            path.read_text() + "\nNon-normative change.\n",
            "main plan change",
        )
        run(refresh, "merge", "--ff-only", "main")
        main = run(self.primary, "rev-parse", "main")
        result = self.refresh(refresh, plan, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("change the pinned plan", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_refresh_rejects_conflicting_trees(self):
        refresh, plan, _ = self.diverge()
        main = self.commit(self.primary, "src.txt", "conflicting main work\n", "main conflict")
        run(refresh, "merge", "--ff-only", "main")
        result = self.refresh(refresh, plan, main)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not clean", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_private_lane_index_only_conflict_stays_not_clean(self):
        index = "specification/plans/README.md"
        old = run(self.primary, "rev-parse", "plan/x")
        text = (self.session / index).read_text()
        plan = self.commit(
            self.session, index, text + "| [p](p.md) | draft | A (M) | — | plan |\n", "x T1: index"
        )
        run(self.primary, "update-ref", "refs/heads/plan/x", plan, old)
        main = self.commit(
            self.primary, index, text + "| [m](m.md) | draft | A (M) | — | main |\n", "main index"
        )
        refresh = Path(self.temp.name) / "refresh"
        run(self.primary, "worktree", "add", "-b", "session/refresh", str(refresh), "main")
        result = self.refresh(refresh, plan, main)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Refresh merge is not clean", result.stderr)
        self.assertNotIn("REMEDY:", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_publication_refuses_advanced_main_for_both_holder_modes(self):
        candidate, main = self.archive_candidate()
        self.commit(self.primary, "later.txt", "later\n", "later")
        for mode in ("primary", "unheld"):
            if mode == "unheld":
                run(self.primary, "switch", "--detach")
            observed = run(self.primary, "rev-parse", "main")
            before = run(self.session, "rev-parse", "HEAD")
            result = self.publish(candidate, main, mode)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Pinned refs moved", result.stderr)
            self.assertEqual(run(self.primary, "rev-parse", "main"), observed)
            self.assertEqual(run(self.primary, "rev-parse", "plan/x"), candidate)
            self.assertEqual(run(self.session, "rev-parse", "HEAD"), before)

    def test_publication_refuses_untracked_collision(self):
        previous, main = self.archive_candidate()
        candidate = self.commit(self.session, "collision.txt", "tracked\n", "x T2: work")
        run(self.primary, "update-ref", "refs/heads/plan/x", candidate, previous)
        (self.primary / "collision.txt").write_text("user data\n")
        result = self.publish(candidate, main, "primary")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Untracked path", result.stderr)
        self.assertEqual((self.primary / "collision.txt").read_text(), "user data\n")
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)

    def test_closed_upgrade_bootstrap_refresh(self):
        previous, _ = self.archive_candidate()
        slug = "plan-amendments-and-closure-links"
        plans = self.session / "specification/plans"
        source = Path(git_land.__file__).resolve().parents[2]
        shutil.copytree(
            source, self.session / "global-skills", ignore=shutil.ignore_patterns("__pycache__")
        )
        run(
            self.session,
            "mv",
            "specification/plans/archive/x.md",
            f"specification/plans/archive/{slug}.md",
        )
        index = plans / "README.md"
        index.write_text(index.read_text().replace("archive/x.md", f"archive/{slug}.md"))
        run(self.session, "add", "--", "specification/plans/README.md", "global-skills")
        run(self.session, "commit", "-m", f"{slug} closure: archive")
        upgrade = run(self.session, "rev-parse", "HEAD")
        target = f"plan/{slug}"
        run(self.primary, "branch", target, upgrade)
        main = self.commit(self.primary, "bootstrap-main.txt", "advanced\n", "main advances")
        wrapper = self.session / "global-skills/implement/scripts/git_land.py"
        result = subprocess.run(
            [
                sys.executable,
                str(wrapper),
                "sync",
                target,
                "--refresh-from-main",
                "--maintainer-approved",
                "--expect-plan",
                upgrade,
                "--expect-main",
                main,
            ],
            cwd=self.session,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        refreshed = run(self.primary, "rev-parse", target)
        self.assertEqual(
            run(self.primary, "rev-list", "--parents", "-n", "1", refreshed).split()[1:],
            [upgrade, main],
        )
        self.assertEqual(run(self.session, "rev-parse", "HEAD"), upgrade)

    def test_common_lock_serialises_registered_mutations(self):
        common = Path(run(self.primary, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        with (common / "agent-workflow-operation.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            child = subprocess.Popen(
                [sys.executable, str(Path(git_land.__file__).resolve()), "sync", "main"],
                cwd=self.session,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                time.sleep(0.2)
                self.assertIsNone(child.poll())
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
            out, err = child.communicate(timeout=10)
            self.assertEqual(child.returncode, 0, out + err)

    def test_refresh_rechecks_pin_before_ref_transaction(self):
        refresh, plan, main = self.diverge()
        before = run(refresh, "rev-parse", "HEAD")
        real = git_land.pinned_refs
        calls = 0

        def move_after_first(root, target, plan_pin, main_pin):
            nonlocal calls
            calls += 1
            if calls == 2:
                run(self.primary, "update-ref", "refs/heads/plan/x", main, plan)
            return real(root, target, plan_pin, main_pin)

        with mock.patch.object(git_land, "pinned_refs", side_effect=move_after_first):
            with self.assertRaisesRegex(git_land.Blocked, "Pinned refs moved"):
                git_land.refresh_from_main(refresh, "plan/x", True, plan, main)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), main)
        self.assertEqual(run(refresh, "rev-parse", "HEAD"), before)

    def test_refresh_rechecks_holder_topology_before_publish(self):
        refresh, plan, main = self.diverge()
        real = git_land.git
        calls = 0

        def add_holder(root, *args, **kwargs):
            nonlocal calls
            if args == ("worktree", "list", "--porcelain", "-z"):
                calls += 1
                if calls == 2:
                    holder = Path(self.temp.name) / "late-holder"
                    run(self.primary, "worktree", "add", str(holder), "plan/x")
            return real(root, *args, **kwargs)

        with mock.patch.object(git_land, "git", side_effect=add_holder):
            with self.assertRaisesRegex(git_land.Blocked, "holders changed"):
                git_land.refresh_from_main(refresh, "plan/x", True, plan, main)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)
        self.assertEqual(run(refresh, "rev-parse", "HEAD"), main)

    def test_refresh_refuses_dirty_or_busy_primary(self):
        refresh, plan, main = self.diverge()
        tracked = self.primary / "src.txt"
        untracked = self.primary / "unrelated.txt"
        untracked.write_text("keep\n")
        for state in ("working", "staged", "operation"):
            with self.subTest(state=state):
                if state != "operation":
                    tracked.write_text("dirty\n")
                    if state == "staged":
                        run(self.primary, "add", "src.txt")
                else:
                    marker = Path(run(self.primary, "rev-parse", "--git-path", "MERGE_HEAD"))
                    if not marker.is_absolute():
                        marker = self.primary / marker
                    marker.write_text(main + "\n")
                before_status = run(self.primary, "status", "--porcelain")
                before_index = run(self.primary, "diff", "--cached")
                before = tracked.read_bytes()
                result = self.refresh(refresh, plan, main)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(run(self.primary, "rev-parse", "main"), main)
                self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)
                self.assertEqual(run(self.primary, "status", "--porcelain"), before_status)
                self.assertEqual(run(self.primary, "diff", "--cached"), before_index)
                self.assertEqual(tracked.read_bytes(), before)
                self.assertEqual(untracked.read_text(), "keep\n")
                if state == "staged":
                    run(self.primary, "restore", "--staged", "src.txt")
                if state != "operation":
                    run(self.primary, "restore", "src.txt")
                else:
                    marker.unlink()

    def test_refresh_rechecks_primary_contents_before_publish(self):
        refresh, plan, main = self.diverge()
        tracked = self.primary / "src.txt"
        real = git_land.pinned_refs
        calls = 0

        def dirty_after_preparation(root, target, plan_pin, main_pin):
            nonlocal calls
            calls += 1
            if calls == 2:
                tracked.write_text("late edit\n")
            return real(root, target, plan_pin, main_pin)

        with mock.patch.object(git_land, "pinned_refs", side_effect=dirty_after_preparation):
            with self.assertRaisesRegex(git_land.Blocked, "Tracked changes"):
                git_land.refresh_from_main(refresh, "plan/x", True, plan, main)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)
        self.assertEqual(tracked.read_text(), "late edit\n")
        self.assertEqual(run(self.primary, "diff", "--cached"), "")
        self.assertEqual(run(refresh, "rev-parse", "HEAD"), main)

    def test_ref_transaction_refuses_compare_and_swap_race(self):
        refresh, plan, main = self.diverge()
        before = run(refresh, "rev-parse", "HEAD")
        real = git_land.pinned_refs
        calls = 0

        def move_after_check(root, target, plan_pin, main_pin):
            nonlocal calls
            calls += 1
            if calls == 2:
                run(self.primary, "update-ref", "refs/heads/plan/x", main, plan)
                return
            real(root, target, plan_pin, main_pin)

        with mock.patch.object(git_land, "pinned_refs", side_effect=move_after_check):
            with self.assertRaisesRegex(git_land.Blocked, "ref transaction refused"):
                git_land.refresh_from_main(refresh, "plan/x", True, plan, main)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), main)
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)
        self.assertEqual(run(refresh, "rev-parse", "HEAD"), before)

    def test_publication_rechecks_main_holder_topology(self):
        candidate, main = self.archive_candidate()
        real = git_land.git
        calls = 0

        def detach_before_publish(root, *args, **kwargs):
            nonlocal calls
            if args == ("worktree", "list", "--porcelain", "-z"):
                calls += 1
                if calls == 2:
                    run(self.primary, "switch", "--detach")
            return real(root, *args, **kwargs)

        with mock.patch.object(git_land, "git", side_effect=detach_before_publish):
            with self.assertRaisesRegex(git_land.Blocked, "holders or session changed"):
                git_land.publish_plan(
                    self.session, "main", True, "plan/x", candidate, main, "primary"
                )
        self.assertEqual(run(self.primary, "rev-parse", "main"), main)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), candidate)
        self.assertEqual(run(self.session, "rev-parse", "HEAD"), candidate)


class PlanTidyTests(PlanFixture):
    """`git:tidy` with archived and integrated plans, on a linear `plan/x`."""

    CTX = "".join(f"l{i}\n" for i in range(1, 11))
    CTX_PATH = "specification/ctx.txt"

    def worktree(self, name, under=".worktrees", at="main", detach=False):
        path = self.primary / under / name
        if detach:
            run(self.primary, "worktree", "add", "--detach", str(path), at)
        else:
            run(self.primary, "worktree", "add", "-b", f"claude/{name}", str(path), at)
        return path

    def age(self, path, hours):
        when = time.time() - hours * 3600
        gitdir = Path(run(path, "rev-parse", "--absolute-git-dir"))
        for target in (path, gitdir / "HEAD", gitdir / "index", gitdir / "logs" / "HEAD"):
            if target.exists():
                os.utime(target, (when, when))

    def attribute(self, path, *slugs):
        gitdir = Path(run(path, "rev-parse", "--absolute-git-dir"))
        (gitdir / git_land.PLANS_MARKER).write_text("".join(f"{s}\n" for s in slugs))

    def branches(self):
        return run(self.primary, "branch", "--format=%(refname:short)").split()

    def common(self):
        return self.primary / ".git"

    def archived_plan(self, mode="ff", extra=(), integrate=True, archive=True):
        """Archive plan `x` on a linear `plan/x`, then integrate it into `main`.

        `ff` fast-forwards main. `rebase` first edits ctx.txt far from the plan's edit and
        `context` edits it two lines away, so the integration rebases the plan's commits.
        With `integrate` false the plan stays unintegrated (main still gets its own edit), and
        with `archive` false it is not archived. Returns the old tip of `plan/x`.
        """
        self.commit(self.primary, self.CTX_PATH, self.CTX, "main: ctx")
        run(self.session, "merge", "--ff-only", "main")
        run(self.primary, "branch", "-f", "plan/x", "main")
        author = Path(self.temp.name).resolve() / "author"
        run(self.primary, "worktree", "add", "-b", "claude/author", str(author), "main")
        self.commit(author, self.CTX_PATH, self.CTX.replace("l1\n", "plan edit\n", 1), "x T1: work")
        if archive:
            self.archive_commit(author, extra)
        tip = run(author, "rev-parse", "HEAD")
        run(
            self.primary,
            "update-ref",
            "refs/heads/plan/x",
            tip,
            run(self.primary, "rev-parse", "plan/x"),
        )
        run(self.primary, "worktree", "remove", "--force", str(author))
        run(self.primary, "branch", "-D", "claude/author")
        if mode == "ff":
            if integrate:
                run(self.primary, "merge", "--ff-only", "plan/x")
            return tip
        line = "l9" if mode == "rebase" else "l3"
        self.commit(
            self.primary, self.CTX_PATH, self.CTX.replace(f"{line}\n", "main edit\n"), "main work"
        )
        if not integrate:
            return tip
        temporary = Path(self.temp.name).resolve() / "integrate"
        run(self.primary, "worktree", "add", "-b", "session/integrate", str(temporary), "plan/x")
        run(temporary, "rebase", "main")
        run(self.primary, "merge", "--ff-only", "session/integrate")
        run(self.primary, "worktree", "remove", "--force", str(temporary))
        run(self.primary, "branch", "-D", "session/integrate")
        return tip

    def archive_commit(self, author, extra):
        path = author / "specification/plans/x.md"
        text = self.review.substitute_metadata(path.read_text(), status="archived")
        text = text.replace(
            "**Implementation verified by:** — | **Implementation verified:** —",
            "**Implementation verified by:** Closer (Model) | **Implementation verified:** 2026-11-16T00:00:00Z",
        )
        archive = path.parent / "archive"
        archive.mkdir()
        path.rename(archive / "x.md")
        (archive / "x.md").write_text(text)
        index = path.parent / "README.md"
        rows = (
            index.read_text()
            .replace("(x.md)", "(archive/x.md)")
            .replace("| ready |", "| archived |")
        )
        row = next(line for line in rows.splitlines() if "(archive/x.md)" in line)
        for slug in extra:
            (archive / f"{slug}.md").write_text(text)
            rows += (
                row.replace("(archive/x.md)", f"(archive/{slug}.md)").replace("[x]", f"[{slug}]")
                + "\n"
            )
        index.write_text(rows)
        names = ["specification/plans/x.md", "specification/plans/README.md"]
        names += [f"specification/plans/archive/{s}.md" for s in ("x", *extra)]
        run(author, "add", "--", *names)
        run(author, "commit", "-m", "x closure: archive")

    def record(self, **fields):
        record = {
            "time": "2026-11-27T00:00:00Z",
            "slug": "x",
            "plan_sha": run(self.primary, "rev-parse", "plan/x"),
            "main_sha": run(self.primary, "rev-parse", "main"),
        }
        record.update(fields)
        with (self.common() / git_land.INTEGRATIONS).open("a") as log:
            log.write(json.dumps(record))
            log.write("\n")

    def log_lines(self):
        text = (self.common() / git_land.TIDY_LOG).read_text()
        return [json.loads(line) for line in text.splitlines()]

    def test_plan_finished_worktree_removable_after_one_hour(self):
        self.archived_plan(extra=("y",))
        w = self.worktree("w")
        self.attribute(w, "x")
        self.age(w, 1.5)
        self.assertIn(
            f"remove worktree {w}: plan x archived and integrated; idle 1.5h",
            git_land.tidy(self.session),
        )
        self.age(w, 0.5)
        self.assertIn(
            f"keep {w}: plan x archived and integrated; removable after 1.0h idle",
            git_land.tidy(self.session),
        )
        self.attribute(w, "x", "y")
        self.age(w, 1.5)
        self.assertIn(
            f"remove worktree {w}: plans x, y archived and integrated; idle 1.5h",
            git_land.tidy(self.session),
        )
        for slugs in (("z",), ("x", "z")):
            self.attribute(w, *slugs)
            self.assertIn(
                f"keep {w}: active 1.5h ago; removable after 2.0d idle or a final land",
                git_land.tidy(self.session),
            )
        self.attribute(w, "x")
        self.age(w, 0.5)
        marker = Path(run(w, "rev-parse", "--absolute-git-dir")) / git_land.DONE_MARKER
        marker.write_text("")
        os.utime(marker, (time.time() - 1800,) * 2)
        self.assertIn(
            f"keep {w}: final land 0.5h ago; removable after 1.0h", git_land.tidy(self.session)
        )

    def test_reused_app_worktree_is_never_plan_finished(self):
        self.archived_plan()
        app = self.worktree("app", under=".claude/worktrees")
        self.attribute(app, "x")
        self.age(app, 1.5)
        kept = f"keep {app}: active 1.5h ago; removable after 2.0d idle or a final land"
        self.assertIn(kept, git_land.tidy(self.session))
        self.assertIn(kept, git_land.tidy(self.session, include_harness=True))
        self.age(app, 49)
        self.assertIn(
            f"remove worktree {app}: idle", git_land.tidy(self.session, include_harness=True)
        )

    def test_apply_deletes_session_and_plan_branches_from_one_dry_run(self):
        self.archived_plan()
        run(self.primary, "branch", "claude/orphan", "main")
        report = git_land.tidy(self.session)
        self.assertIn("delete branch claude/orphan", report)
        self.assertIn("delete plan branch plan/x (at ", report)
        applied = git_land.tidy(self.session, apply=True)
        self.assertNotIn("changed since the dry run", applied)
        self.assertIn("deleted branch plan/x (was ", applied)
        self.assertIn("restore with `git branch plan/x ", applied)
        self.assertNotIn("plan/x", self.branches())
        self.assertNotIn("claude/orphan", self.branches())

    def test_merge_commit_integration_needs_no_log(self):
        tip = self.archived_plan(integrate=False)
        run(self.primary, "merge", "--no-ff", "-m", "Merge pull request", "plan/x")
        self.assertEqual(run(self.primary, "rev-parse", "main^2"), tip)
        self.assertFalse((self.common() / git_land.INTEGRATIONS).exists())
        self.assertIn("delete plan branch plan/x (at ", git_land.tidy(self.session))
        applied = git_land.tidy(self.session, apply=True)
        self.assertIn("deleted branch plan/x (was ", applied)
        self.assertNotIn("plan/x", self.branches())

    def test_commit_after_the_merge_keeps_the_plan_branch(self):
        self.archived_plan(integrate=False)
        run(self.primary, "merge", "--no-ff", "-m", "Merge pull request", "plan/x")
        run(
            self.primary,
            "update-ref",
            "refs/heads/plan/x",
            run(self.primary, "rev-parse", "main^2"),
        )
        author = Path(self.temp.name).resolve() / "later"
        run(self.primary, "worktree", "add", "-b", "claude/later", str(author), "plan/x")
        self.commit(author, "later.txt", "l\n", "x R1: later")
        run(self.primary, "update-ref", "refs/heads/plan/x", run(author, "rev-parse", "HEAD"))
        run(self.primary, "worktree", "remove", "--force", str(author))
        self.assertNotIn("delete plan branch plan/x", git_land.tidy(self.session))
        self.assertIn("plan/x", self.branches())

    def test_saved_list_with_only_a_plan_branch_and_older_lists(self):
        self.archived_plan()
        self.assertIn("Dry run saved", git_land.tidy(self.session))
        saved = self.common() / git_land.TIDY_PLAN
        data = json.loads(saved.read_text())
        self.assertEqual(len(data["plan_branches"]), 1)
        run(self.primary, "branch", "claude/orphan", "main")
        git_land.tidy(self.session)
        data = json.loads(saved.read_text())
        del data["plan_branches"]
        saved.write_text(json.dumps(data))
        applied = git_land.tidy(self.session, apply=True)
        self.assertIn("deleted branch claude/orphan", applied)
        self.assertIn("skip plan branch plan/x: not in the saved dry run", applied)
        self.assertIn("plan/x", self.branches())

    def test_plan_branch_moved_after_dry_run_is_skipped(self):
        self.archived_plan()
        git_land.tidy(self.session)
        self.commit(self.primary, "other.txt", "o\n", "other work")
        run(self.primary, "branch", "-f", "plan/x", "main")
        applied = git_land.tidy(self.session, apply=True)
        self.assertIn("skip plan branch plan/x: changed since the dry run", applied)
        self.assertIn("plan/x", self.branches())

    def test_plan_branch_needs_archive_and_release(self):
        report = git_land.tidy(self.session)
        self.assertNotIn("plan/x", report)  # not archived: nothing printed
        self.archived_plan()
        holder = self.primary / ".worktrees" / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        self.assertIn(
            f"keep plan/x: checked out in {holder}; run git:release there",
            git_land.tidy(self.session),
        )

    def test_rebased_integration_is_proved_by_git_cherry(self):
        self.archived_plan("rebase")
        self.assertTrue(
            all(
                l.startswith("-")
                for l in run(self.primary, "cherry", "main", "plan/x").splitlines()
            )
        )
        self.assertIn("delete plan branch plan/x (at ", git_land.tidy(self.session))

    def test_changed_context_needs_an_integration_record(self):
        self.archived_plan("context")
        self.assertTrue(
            any(
                l.startswith("+")
                for l in run(self.primary, "cherry", "main", "plan/x").splitlines()
            )
        )
        w = self.worktree("w")
        self.attribute(w, "x")
        self.age(w, 1.5)
        run(self.primary, "branch", "claude/orphan", "main")
        report = git_land.tidy(self.session)
        self.assertIn(
            "keep plan/x: plan archived, but main does not provably contain its commits; "
            "compare with `git cherry -v main plan/x`, then delete it by hand with "
            "`git branch -D plan/x`",
            report,
        )
        self.assertNotIn("delete plan branch", report)
        self.assertIn(f"keep {w}: active 1.5h ago", report)
        saved = json.loads((self.common() / git_land.TIDY_PLAN).read_text())
        self.assertEqual(saved["plan_branches"], [])
        git_land.tidy(self.session, apply=True)
        self.assertIn("plan/x", self.branches())
        for ignored in (
            {"plan_sha": run(self.primary, "rev-parse", "main")},
            {"main_sha": run(self.primary, "rev-parse", "plan/x")},
            {"slug": "y"},
        ):
            self.record(**ignored)
        self.record(slug="x", plan_sha="short")
        (self.common() / git_land.INTEGRATIONS).open("a").write('not json\n{"slug": "x"}\n')
        self.assertNotIn("delete plan branch", git_land.tidy(self.session))
        self.record()
        report = git_land.tidy(self.session)
        self.assertIn("delete plan branch plan/x (at ", report)
        self.assertIn(f"remove worktree {w}: plan x archived and integrated; idle 1.5h", report)

    def test_dependants_keep_a_rebased_plan_branch(self):
        old = self.archived_plan("rebase")
        dirty = self.worktree("dirty", at=old, detach=True)
        (dirty / self.CTX_PATH).write_text("wip\n")
        detached = self.worktree("detached", under=".claude/worktrees", at=old, detach=True)
        held = self.worktree("held", under=".claude/worktrees", at=old)
        run(self.primary, "branch", "claude/old", old)
        for path in (dirty, detached, held):
            self.age(path, 72)
        report = git_land.tidy(self.session)
        self.assertIn("delete branch claude/old", report)
        self.assertIn(f"keep {dirty}: uncommitted changes", report)
        self.assertIn(f"harness {detached}: idle 3.0d", report)
        self.assertNotIn("unmerged commits", report)
        needed = next(
            l for l in report.splitlines() if l.startswith("keep plan/x: still needed by")
        )
        for item in (dirty, detached, held, "claude/held"):
            self.assertIn(str(item), needed)
        self.assertNotIn("claude/old", needed)
        self.assertNotIn("delete plan branch", report)
        run(self.primary, "worktree", "remove", "--force", str(dirty))
        run(self.primary, "worktree", "remove", "--force", str(detached))
        run(self.primary, "worktree", "remove", "--force", str(held))
        run(self.primary, "branch", "-D", "claude/held")
        report = git_land.tidy(self.session)
        self.assertIn("delete branch claude/old", report)
        self.assertIn("delete plan branch plan/x (at ", report)

    def test_failed_dependent_removal_keeps_the_plan_branch(self):
        old = self.archived_plan("rebase")
        w = self.worktree("w", at=old)
        self.age(w, 72)
        self.assertIn("delete plan branch plan/x", git_land.tidy(self.session))
        real = git_land.git

        def fail_removal(root, *args, **kwargs):
            if args[:2] == ("worktree", "remove"):
                return completed(1, "", "boom")
            return real(root, *args, **kwargs)

        with mock.patch.object(git_land, "git", side_effect=fail_removal):
            applied = git_land.tidy(self.session, apply=True)
        self.assertIn(f"failed to remove {w}", applied)
        self.assertIn(f"skip plan branch plan/x: still needed by {w}", applied)
        self.assertIn("plan/x", self.branches())

    def test_apply_logs_each_removal_and_dry_run_logs_nothing(self):
        self.archived_plan()
        w = self.worktree("w")
        self.age(w, 72)
        gone = self.worktree("gone")
        shutil.rmtree(gone)
        run(self.primary, "branch", "claude/orphan", "main")
        git_land.tidy(self.session)
        self.assertFalse((self.common() / git_land.TIDY_LOG).exists())
        git_land.tidy(self.session, apply=True)
        records = self.log_lines()
        keys = {"time", "source", "kind", "path", "branch", "sha", "reason"}
        self.assertTrue(all(set(r) == keys and r["source"] == "tidy" for r in records))
        by_kind = {}
        for record in records:
            by_kind.setdefault(record["kind"], []).append(record)
        self.assertEqual([r["path"] for r in by_kind["worktree"]], [str(w)])
        self.assertEqual(by_kind["worktree"][0]["branch"], "claude/w")
        self.assertEqual(by_kind["worktree"][0]["sha"], run(self.primary, "rev-parse", "main"))
        self.assertEqual(
            sorted(r["branch"] for r in by_kind["branch"]), ["claude/orphan", "claude/w", "plan/x"]
        )
        self.assertTrue(all(r["path"] is None and len(r["sha"]) == 40 for r in by_kind["branch"]))
        self.assertEqual([r["path"] for r in by_kind["prune"]], [str(gone)])
        self.assertEqual(by_kind["prune"][0]["reason"], "missing worktree record pruned")
        self.assertRegex(records[0]["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_unwritable_log_never_blocks_removal(self):
        self.archived_plan()
        w = self.worktree("w")
        self.age(w, 72)
        (self.common() / git_land.TIDY_LOG).mkdir()
        git_land.tidy(self.session)
        applied = git_land.tidy(self.session, apply=True)
        self.assertIn("NOTE: could not append to the removal log", applied)
        self.assertEqual(applied.count("NOTE: could not append"), 1)
        self.assertFalse(w.exists())

    def test_non_regenerable_ignored_paths_are_named(self):
        w = self.worktree("w")
        (self.common() / "info" / "exclude").write_text("scratch/\nnode_modules/\n")
        for name in ("scratch", "node_modules"):
            (w / name).mkdir()
            (w / name / "f.txt").write_text("ignored\n")
        self.age(w, 72)
        report = git_land.tidy(self.session)
        self.assertIn(f"remove worktree {w}: idle 3.0d; deletes 2 ignored path(s)", report)
        self.assertIn("\n  ignored but not regenerable: scratch/", report)
        self.assertNotIn("node_modules", report.split("ignored but not regenerable")[1])
        run(self.primary, "config", "--add", "agent-workflow.tidyRegenerable", "scratch/")
        self.assertNotIn("ignored but not regenerable", git_land.tidy(self.session))

    def test_regenerable_matching_rules(self):
        patterns = [*git_land.REGENERABLE, "build/out/", "gen/*.js"]
        for entry in (
            "node_modules/",
            "a/node_modules/",
            "pkg/foo.pyc",
            ".DS_Store",
            "x.tsbuildinfo",
        ):
            self.assertTrue(git_land.is_regenerable(entry, patterns), entry)
        self.assertTrue(git_land.is_regenerable("build/out/", patterns))
        self.assertTrue(git_land.is_regenerable("gen/a/b.js", patterns))
        for entry in ("node_modules", "scratch/", "build/other/", "out.txt", ".env.local"):
            self.assertFalse(git_land.is_regenerable(entry, patterns), entry)
        self.assertEqual(git_land._needed(list("abcdefg")), "a, b, c, d, e, …")

    def integrator(self):
        """A session worktree synced to `plan/x`, as the maintainer's integration land runs from."""
        w = self.worktree("integ")
        git_land.sync_command(w, "plan/x")
        return w

    def integrate(self, w, **kwargs):
        return git_land.land(w, "main", approved=True, **kwargs)

    def integration_records(self):
        path = self.common() / git_land.INTEGRATIONS
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def cleanup_lines(self, output):
        return [line for line in output.splitlines() if line.startswith("CLEANUP:")]

    def test_integration_through_worktree_keeps_the_named_worktree(self):
        self.archived_plan("rebase", integrate=False)
        integ = self.integrator()
        code, out, err = invoke(
            self.primary, ["land", "main", "--maintainer-approved", "--worktree", str(integ)]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith(f"worktree: {integ} (claude/integ)\n"), out)
        self.assertIn(f"CLEANUP: kept {integ}: this session's worktree", out)
        self.assertTrue(integ.is_dir())
        for line in self.cleanup_lines(out):
            self.assertNotRegex(line, rf"{re.escape(str(self.primary))}[: ]")
        self.assertNotIn("CLEANUP: removed worktree " + str(integ), out)

    def test_integration_removes_finished_leftovers_and_keeps_the_rest(self):
        self.archived_plan("rebase", integrate=False)
        run(self.primary, "branch", "plan/other", "main")
        finished, active, dirty = (
            self.worktree("finished"),
            self.worktree("active"),
            self.worktree("dirty"),
        )
        unmerged, both = self.worktree("unmerged"), self.worktree("both")
        app = self.worktree("app", under=".claude/worktrees")
        holder = self.primary / ".worktrees" / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/other")
        (dirty / "src.txt").write_text("wip\n")
        self.commit(unmerged, "src.txt", "unlanded\n", "unlanded")
        for path in (finished, active, dirty, unmerged, both, app, holder):
            self.attribute(path, "x")
        self.attribute(both, "x", "z")
        for path in (finished, dirty, unmerged, both, app):
            self.age(path, 2)
        integ = self.integrator()
        out = self.integrate(integ)
        lines = out.splitlines()
        landed = next(i for i, l in enumerate(lines) if l.startswith("OK: landed"))
        cleanup = self.cleanup_lines(out)
        self.assertTrue(cleanup)
        self.assertTrue(all(lines.index(l) > landed for l in cleanup))
        self.assertIn(
            f"CLEANUP: removed worktree {finished} (plan x archived and integrated; idle 2.0h)", out
        )
        self.assertRegex(
            out,
            r"CLEANUP: deleted branch claude/finished \(was \w{12}; restore with `git branch claude/finished \w{12}`\)",
        )
        self.assertIn("CLEANUP: deleted branch plan/x (was ", out)
        self.assertIn(f"CLEANUP: kept {integ}: this session's worktree", out)
        self.assertIn(f"CLEANUP: kept {dirty}: uncommitted changes", out)
        self.assertIn(f"CLEANUP: kept {unmerged}: unmerged commits", out)
        self.assertIn(
            f"CLEANUP: kept {active}: plan x archived and integrated; removable after 1.0h idle",
            out,
        )
        self.assertIn(
            f"CLEANUP: kept {app}: owned by the Claude app: archive the session there", out
        )
        self.assertIn(f"CLEANUP: kept {both}: also attributed to unfinished plan z", out)
        self.assertNotIn(str(holder), out)
        for path in (active, dirty, unmerged, both, app, holder, integ, self.primary):
            self.assertTrue(path.exists())
        self.assertFalse(finished.exists())
        self.assertFalse({"claude/finished", "plan/x"} & set(self.branches()))
        self.assertFalse(any(f"{self.primary}:" in l or f"{self.primary} " in l for l in cleanup))
        records = self.log_lines()
        self.assertTrue(all(r["source"] == "land" for r in records))
        self.assertEqual(
            sorted((r["kind"], r["branch"]) for r in records),
            [("branch", "claude/finished"), ("branch", "plan/x"), ("worktree", "claude/finished")],
        )

    def test_old_commits_keep_the_plan_branch_but_not_unheld_branches(self):
        old = self.archived_plan("rebase", integrate=False)
        app = self.worktree("app", under=".claude/worktrees", at=old, detach=True)
        self.attribute(app, "x")
        self.age(app, 2)
        run(self.primary, "branch", "claude/old", old)
        out = self.integrate(self.integrator())
        self.assertIn(
            f"CLEANUP: deleted branch claude/old (was {old[:12]}; restore with `git branch claude/old {old[:12]}`)",
            out,
        )
        self.assertIn(
            f"CLEANUP: kept plan/x: still needed by {app}; git:tidy deletes it once they are gone",
            out,
        )
        self.assertIn("plan/x", self.branches())
        self.assertNotIn("claude/old", self.branches())

    def test_changed_context_integration_is_recorded_and_cleaned_up(self):
        old = self.archived_plan("context", integrate=False)
        finished = self.worktree("finished")
        self.attribute(finished, "x")
        self.age(finished, 2)
        out = self.integrate(self.integrator())
        self.assertTrue(
            any(l.startswith("+") for l in run(self.primary, "cherry", "main", old).splitlines())
        )
        (record,) = self.integration_records()
        self.assertEqual(
            {k: record[k] for k in ("slug", "plan_sha", "main_sha")},
            {"slug": "x", "plan_sha": old, "main_sha": run(self.primary, "rev-parse", "main")},
        )
        self.assertIn(f"CLEANUP: removed worktree {finished}", out)
        self.assertIn("CLEANUP: deleted branch plan/x (was ", out)

    def test_no_cleanup_still_records_and_tidy_then_lists_the_plan_branch(self):
        self.archived_plan("context", integrate=False)
        out = self.integrate(self.integrator(), cleanup=False)
        self.assertNotIn("CLEANUP", out)
        self.assertEqual(len(self.integration_records()), 1)
        self.assertIn("plan/x", self.branches())
        self.assertIn("delete plan branch plan/x (at ", git_land.tidy(self.session))

    def test_unwritable_record_still_cleans_up_from_memory(self):
        self.archived_plan("context", integrate=False)
        (self.common() / git_land.INTEGRATIONS).mkdir()
        out = self.integrate(self.integrator())
        self.assertIn("NOTE: could not record the integration of x in ", out)
        self.assertIn("git:tidy may not recognise it", out)
        self.assertIn("CLEANUP: deleted branch plan/x (was ", out)
        self.assertNotIn("BLOCKED:", out)

    def test_lands_that_integrate_nothing_record_nothing(self):
        self.archived_plan("rebase", integrate=False)
        integ = self.integrator()
        git_land.sync(integ, "main")  # rebases first, so the land has nothing to record
        out = self.integrate(integ)
        self.assertIn("OK: landed", out)
        self.assertEqual(self.integration_records(), [])
        self.assertNotIn("CLEANUP", out)

    def test_unapproved_plan_and_empty_lands_record_nothing(self):
        self.archived_plan("rebase", integrate=False)
        integ = self.integrator()
        out = git_land.land(integ, "main")  # specification-only, so allowed without approval
        self.assertIn("OK: landed", out)
        self.assertEqual(self.integration_records(), [])
        self.assertNotIn("CLEANUP", out)
        self.assertIn("plan/x", self.branches())
        w = self.worktree("w")
        self.commit(w, "specification/more.txt", "m\n", "x T2: more")
        self.assertNotIn("CLEANUP", git_land.land(w, "plan/x"))
        self.assertEqual(self.integration_records(), [])
        again = self.integrate(integ)
        self.assertIn("nothing to land", again)
        self.assertEqual(self.integration_records(), [])
        self.assertNotIn("CLEANUP", again)

    def test_final_marker_line_precedes_cleanup_lines(self):
        self.archived_plan("rebase", integrate=False)
        finished = self.worktree("finished")
        self.attribute(finished, "x")
        self.age(finished, 2)
        lines = self.integrate(self.integrator(), final=True).splitlines()
        marker = next(i for i, l in enumerate(lines) if "marked this worktree finished" in l)
        landed = next(i for i, l in enumerate(lines) if l.startswith("OK: landed"))
        first = next(i for i, l in enumerate(lines) if l.startswith("CLEANUP:"))
        self.assertLess(landed, marker)
        self.assertLess(marker, first)

    def test_non_regenerable_ignored_path_keeps_the_worktree(self):
        self.archived_plan("rebase", integrate=False)
        (self.common() / "info" / "exclude").write_text("scratch/\n")
        w = self.worktree("w")
        (w / "scratch").mkdir()
        (w / "scratch" / "notes.txt").write_text("ignored\n")
        self.attribute(w, "x")
        self.age(w, 2)
        out = self.integrate(self.integrator())
        self.assertIn(
            f"CLEANUP: kept {w}: ignored paths not on the regenerable list: scratch/", out
        )
        self.assertTrue(w.exists())

    def test_older_archived_plan_branches_are_left_for_tidy(self):
        self.archived_plan("rebase", extra=("y",), integrate=False)
        run(self.primary, "branch", "plan/y", "main")
        out = self.integrate(self.integrator())
        self.assertIn("CLEANUP: deleted branch plan/x (was ", out)
        self.assertNotIn("plan/y", out)
        self.assertIn("plan/y", self.branches())
        self.assertIn("delete plan branch plan/y (at ", git_land.tidy(self.session))

    def test_unarchived_plan_is_kept(self):
        self.archived_plan("rebase", integrate=False, archive=False)
        out = self.integrate(self.integrator())
        self.assertIn("CLEANUP: kept plan/x: plan not archived on main", out)
        self.assertIn("plan/x", self.branches())

    def test_failed_removal_is_a_note_and_never_changes_the_land(self):
        self.archived_plan("rebase", integrate=False)
        finished = self.worktree("finished")
        self.attribute(finished, "x")
        self.age(finished, 2)
        integ = self.integrator()
        real = git_land.git

        def fail_removal(root, *args, **kwargs):
            if args[:2] == ("worktree", "remove"):
                return completed(1, "", "boom\nmore")
            return real(root, *args, **kwargs)

        with mock.patch.object(git_land, "git", side_effect=fail_removal):
            out = self.integrate(integ)
        self.assertRegex(out, r"(?m)^OK: landed \d+ commit\(s\) on main in .+ at \w{12}$")
        self.assertIn(f"NOTE: could not remove {finished}: boom; run bun run git:tidy later", out)
        self.assertFalse(
            any(l.startswith(("BLOCKED:", "GIT WRITE DENIED:")) for l in out.splitlines())
        )
        self.assertTrue(finished.exists())

    def test_cli_refuses_no_cleanup_with_ff_only(self):
        old = os.getcwd()
        os.chdir(self.session)
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                self.assertEqual(git_land.main(["land", "main", "--no-cleanup", "--ff-only"]), 1)
            self.assertIn("BLOCKED: --no-cleanup cannot be combined with --ff-only", err.getvalue())
        finally:
            os.chdir(old)


REASONS = ("Operation not permitted", "Permission denied", "Read-only file system")


def completed(returncode=1, out="", err=""):
    return subprocess.CompletedProcess([], returncode, out, err)


@contextmanager
def intercept(handler):
    """Replace chosen Git subprocess results; handler(root, args) returns a result or None for the real call."""
    real = subprocess.run
    calls = []

    def fake(cmd, *args, **kwargs):
        root, git_args = Path(cmd[2]), tuple(cmd[3:])
        calls.append((root, git_args, kwargs.get("env")))
        outcome = handler(root, git_args)
        return real(cmd, *args, **kwargs) if outcome is None else outcome

    with mock.patch.object(git_land.subprocess, "run", fake):
        yield calls


class DiagnosticTests(Fixture):
    def cli(self, root, argv):
        old = os.getcwd()
        os.chdir(root)
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                code = git_land.main(argv)
        finally:
            os.chdir(old)
        return code, err.getvalue()

    def lock_line(self, ref, reason="Operation not permitted"):
        return (
            f"fatal: cannot lock ref 'refs/heads/{ref}': "
            f"Unable to create '{self.primary}/.git/refs/heads/{ref}.lock': {reason}"
        )

    def diverge(self):
        self.commit(self.primary, "specification/other.md", "other\n")
        return self.commit(self.session, "specification/plan.md", "mine\n")

    def marker(self, name="rebase-merge", **overrides):
        path = Path(run(self.session, "rev-parse", "--path-format=absolute", "--git-path", name))
        path.mkdir(parents=True)
        values = {
            "head-name": "refs/heads/claude/session",
            "orig-head": run(self.session, "rev-parse", "HEAD"),
            "onto": run(self.primary, "rev-parse", "main"),
            **overrides,
        }
        for key, value in values.items():
            (path / key).write_text(value + "\n")
        return path

    def rebase_handler(self, denial, abort=None):
        state = {"marker": None}

        def handler(root, args):
            if args == ("rebase", "main"):
                state["marker"] = self.marker()
                return completed(err=denial + "\n")
            if args == ("rebase", "--abort") and abort:
                return abort(state["marker"])
            return None

        return handler

    def test_incident_session_branch_locks_are_write_denials(self):
        base = Path(self.temp.name).resolve()
        for ident in ("3ead", "fde7"):
            with self.subTest(ident):
                worktree = base / ident / "repo"
                run(self.primary, "worktree", "add", "--detach", str(worktree), "main")
                line = self.lock_line(f"session/{ident}")
                handler = lambda root, args: (
                    completed(err=line + "\n") if args[:2] == ("switch", "-c") else None
                )
                with intercept(handler):
                    code, err = self.cli(worktree, ["sync", "main"])
                self.assertEqual(code, 1)
                self.assertTrue(err.startswith("GIT WRITE DENIED:"), err)
                self.assertIn(f"git switch -c session/{ident}", err)
                self.assertIn(f"worktree: {worktree}", err)
                self.assertIn(line, err)
                self.assertIsNone(git_land.current_branch(worktree))

    def test_plan_branch_creation_denial_for_each_reason(self):
        self.commit(self.primary, "specification/plans/metrics.md", "plan\n")
        for reason in REASONS:
            with self.subTest(reason):
                line = f"fatal: Unable to create '{self.primary}/.git/refs/heads/plan/metrics.lock': {reason}"
                handler = lambda root, args: (
                    completed(err=line + "\n") if args[0] == "branch" else None
                )
                with intercept(handler), self.assertRaises(git_land.GitWriteDenied) as caught:
                    git_land.sync(self.session, "plan/metrics", create=True)
                self.assertIn("git branch plan/metrics main", str(caught.exception))
                self.assertIn(line, str(caught.exception))
                self.assertNotIn(
                    "plan/metrics", run(self.primary, "branch", "--format=%(refname:short)").split()
                )

    def test_rebase_write_denial_without_markers_skips_abort(self):
        self.diverge()
        for reason in REASONS:
            with self.subTest(reason):
                line = (
                    f"error: could not create temporary {self.session}/.git/rebase-merge: {reason}"
                )
                handler = lambda root, args: (
                    completed(err=line + "\n") if args == ("rebase", "main") else None
                )
                with (
                    intercept(handler) as calls,
                    self.assertRaises(git_land.GitWriteDenied) as caught,
                ):
                    git_land.land(self.session, "main")
                text = str(caught.exception)
                self.assertIn("git rebase main", text)
                self.assertIn(line, text)
                self.assertIn("No rebase markers remain", text)
                self.assertNotIn(("rebase", "--abort"), [args for _, args, _ in calls])
                rebase_env = next(env for _, args, env in calls if args == ("rebase", "main"))
                self.assertEqual(rebase_env["LC_ALL"], "C")
                self.assertIn("PATH", rebase_env)

    def test_held_target_merge_denial_names_holder_and_tolerates_updating(self):
        holder = Path(self.temp.name).resolve() / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        self.commit(self.session, "src.txt", "task\n")
        for reason in REASONS:
            with self.subTest(reason):
                line = f"error: unable to create file src.txt: {reason}"
                handler = lambda root, args: (
                    completed(out=f"Updating {'a' * 7}..{'b' * 7}\n", err=line + "\n")
                    if args[:2] == ("merge", "--ff-only")
                    else None
                )
                with intercept(handler), self.assertRaises(git_land.GitWriteDenied) as caught:
                    git_land.land(self.session, "plan/x")
                text = str(caught.exception)
                self.assertIn(f"target holder: plan/x is checked out in {holder}", text)
                self.assertIn(f"worktree: {holder}", text)
                self.assertIn("Updating", text)
                self.assertIn(line, text)

    def test_unheld_update_ref_denial_for_each_reason(self):
        self.commit(self.session, "src.txt", "task\n")
        before = run(self.primary, "rev-parse", "plan/x")
        for reason in REASONS:
            with self.subTest(reason):
                line = f"fatal: update_ref failed for ref 'refs/heads/plan/x': {self.lock_line('plan/x', reason)[7:]}"
                handler = lambda root, args: (
                    completed(err=line + "\n") if args[0] == "update-ref" else None
                )
                with intercept(handler), self.assertRaises(git_land.GitWriteDenied) as caught:
                    git_land.land(self.session, "plan/x")
                self.assertIn("git update-ref refs/heads/plan/x", str(caught.exception))
                self.assertIn(line, str(caught.exception))
                self.assertEqual(run(self.primary, "rev-parse", "plan/x"), before)

    def test_denial_cli_label_and_unclassified_cli_label(self):
        self.commit(self.session, "src.txt", "task\n")
        denied = lambda root, args: (
            completed(err=self.lock_line("plan/x") + "\n") if args[0] == "update-ref" else None
        )
        with intercept(denied):
            code, err = self.cli(self.session, ["land", "plan/x"])
        self.assertEqual((code, err.startswith("GIT WRITE DENIED:")), (1, True))
        code, err = self.cli(self.session, ["land", "plan/missing"])
        self.assertEqual((code, err.startswith("BLOCKED:")), (1, True))

    def test_rebase_denial_with_successful_abort_reports_both(self):
        self.diverge()

        def abort(marker):
            shutil.rmtree(marker)
            return completed(0, out="aborted\n")

        with (
            intercept(self.rebase_handler(self.lock_line("claude/session"), abort)),
            self.assertRaises(git_land.GitWriteDenied) as caught,
        ):
            git_land.land(self.session, "main")
        text = str(caught.exception)
        self.assertIn(self.lock_line("claude/session"), text)
        self.assertIn("Rebase aborted successfully", text)
        self.assertIn("git rebase --abort", text)
        self.assertIn("aborted", text)

    def test_failed_abort_is_hard_stop_with_both_outputs(self):
        self.diverge()
        abort = lambda marker: completed(1, err="fatal: abort exploded\n")
        with (
            intercept(self.rebase_handler(self.lock_line("claude/session"), abort)),
            self.assertRaises(git_land.Blocked) as caught,
        ):
            git_land.land(self.session, "main")
        self.assertNotIsInstance(caught.exception, git_land.GitWriteDenied)
        text = str(caught.exception)
        self.assertIn(self.lock_line("claude/session"), text)
        self.assertIn("git rebase --abort failed", text)
        self.assertIn("abort exploded", text)
        self.assertIn("Operator inspection required", text)

    def test_zero_status_abort_leaving_markers_is_hard_stop(self):
        self.diverge()
        abort = lambda marker: completed(0)
        with (
            intercept(self.rebase_handler(self.lock_line("claude/session"), abort)),
            self.assertRaises(git_land.Blocked) as caught,
        ):
            git_land.land(self.session, "main")
        self.assertNotIsInstance(caught.exception, git_land.GitWriteDenied)
        self.assertIn("exited 0 but rebase-merge remains", str(caught.exception))

    def test_mismatched_marker_metadata_blocks_without_abort(self):
        self.diverge()
        denial = self.lock_line("claude/session")

        def handler(root, args):
            if args == ("rebase", "main"):
                self.marker(**{"orig-head": "0" * 40})
                return completed(err=denial + "\n")
            return None

        with intercept(handler) as calls, self.assertRaises(git_land.Blocked) as caught:
            git_land.land(self.session, "main")
        self.assertNotIsInstance(caught.exception, git_land.GitWriteDenied)
        self.assertIn("does not match this rebase", str(caught.exception))
        self.assertNotIn(("rebase", "--abort"), [args for _, args, _ in calls])

    def test_preexisting_marker_blocks_before_rebase(self):
        self.diverge()
        self.marker()
        with (
            intercept(lambda root, args: None) as calls,
            self.assertRaisesRegex(git_land.Blocked, "in progress"),
        ):
            git_land.land(self.session, "main")
        self.assertNotIn(("rebase", "main"), [args for _, args, _ in calls])

    def test_inaccessible_probe_after_failure_is_hard_stop(self):
        self.diverge()
        denial = self.lock_line("claude/session")
        failed = {"rebase": False}
        real_lstat = Path.lstat

        def handler(root, args):
            if args == ("rebase", "main"):
                failed["rebase"] = True
                return completed(err=denial + "\n")
            return None

        def lstat(path, *args, **kwargs):
            if failed["rebase"] and path.name.startswith("rebase-"):
                raise PermissionError(13, "Permission denied", str(path))
            return real_lstat(path, *args, **kwargs)

        with (
            intercept(handler),
            mock.patch.object(Path, "lstat", lstat),
            self.assertRaises(git_land.Blocked) as caught,
        ):
            git_land.land(self.session, "main")
        self.assertNotIsInstance(caught.exception, git_land.GitWriteDenied)
        self.assertIn("could not be verified", str(caught.exception))
        self.assertIn(denial, str(caught.exception))

    def test_ambiguous_output_stays_blocked(self):
        self.commit(self.session, "src.txt", "task\n")
        denial = self.lock_line("plan/x")
        stale = "fatal: cannot lock ref 'refs/heads/plan/x': is at aaaa but expected bbbb"
        contention = (
            f"fatal: Unable to create '{self.primary}/.git/refs/heads/plan/x.lock': File exists."
        )
        cases = {
            "mixed stderr with hook failure": completed(
                err=f"{denial}\nerror: hook declined to update refs/heads/plan/x\n"
            ),
            "mixed stderr with stale ref": completed(err=f"{denial}\n{stale}\n"),
            "stdout and stderr": completed(out="some progress\n", err=denial + "\n"),
            "stdout-only denial": completed(out=denial + "\n"),
            "hook text with permission phrase": completed(
                err="error: pre-update hook failed: Permission denied\n"
            ),
            "unfamiliar format": completed(err="fatal: something Operation not permitted\n"),
            "lock contention": completed(err=contention + "\n"),
            "stale tip": completed(err=stale + "\n"),
            "updating line outside merge": completed(
                out="Updating aaaaaaa..bbbbbbb\n", err=denial + "\n"
            ),
        }
        for name, outcome in cases.items():
            with self.subTest(name):
                handler = lambda root, args: outcome if args[0] == "update-ref" else None
                with intercept(handler), self.assertRaises(git_land.Blocked) as caught:
                    git_land.land(self.session, "plan/x")
                self.assertNotIsInstance(caught.exception, git_land.GitWriteDenied)

    def test_workflow_refusals_are_not_write_denials(self):
        self.commit(self.session, "src.txt", "changed\n")
        with self.assertRaises(git_land.Blocked) as caught:
            git_land.land(self.session, "main")
        self.assertNotIsInstance(caught.exception, git_land.GitWriteDenied)
        self.assertIn("maintainer approval", str(caught.exception))
        self.commit(self.primary, "specification/plan.md", "theirs\n")
        self.commit(self.session, "specification/plan.md", "mine\n")
        with self.assertRaises(git_land.Blocked) as caught:
            git_land.land(self.session, "main", approved=True)
        self.assertNotIsInstance(caught.exception, git_land.GitWriteDenied)
        self.assertIn("conflicted", str(caught.exception))


@contextmanager
def probe_os(mkdir=None, rmdir=None):
    """Patch the wrapper's mkdir and rmdir; an errno value raises it, None runs the real call."""
    real_mkdir, real_rmdir = os.mkdir, os.rmdir
    calls = {"mkdir": [], "rmdir": []}

    def make(name, real, code):
        def fake(path, *args, **kwargs):
            calls[name].append(Path(path))
            if code:
                raise OSError(code, os.strerror(code), str(path))
            return real(path, *args, **kwargs)

        return fake

    with (
        mock.patch.object(git_land.os, "mkdir", make("mkdir", real_mkdir, mkdir)),
        mock.patch.object(git_land.os, "rmdir", make("rmdir", real_rmdir, rmdir)),
    ):
        yield calls


def files_backend_args():
    """`--ref-format=files` when the installed Git accepts it; older Git has only the files backend."""
    with tempfile.TemporaryDirectory() as probe:
        ok = (
            subprocess.run(
                ["git", "init", "--ref-format=files", probe], capture_output=True
            ).returncode
            == 0
        )
    return ("--ref-format=files",) if ok else ()


class MissingRefDirectoryTests(Fixture):
    def setUp(self):
        super().setUp()
        self.base = Path(self.temp.name).resolve()
        self.common = self.primary / ".git"
        self.sessions = self.common / "refs" / "heads" / "session"
        self.detached = self.base / "64da" / "codex-git-fixture"
        run(self.primary, "worktree", "add", "--detach", str(self.detached), "main")

    def native(self, ref="session/64da", path=None, prefix=""):
        path = path or f"{self.common}/refs/heads/{ref}"
        return f"fatal: {prefix}cannot lock ref 'refs/heads/{ref}': unable to create directory for {path}"

    def sync_with(self, stderr, handler_extra=None, mkdir=None, rmdir=None, root=None):
        line = stderr if isinstance(stderr, str) else None
        outcome = completed(err=line + "\n") if line else stderr
        handler = lambda r, args: outcome if args[:2] == ("switch", "-c") else None
        with intercept(handler), probe_os(mkdir, rmdir) as calls:
            try:
                git_land.sync(root or self.detached, "main")
            except git_land.Blocked as exc:
                return exc, calls
        self.fail("expected a Blocked error")

    def test_native_shape_is_denied_for_each_probe_errno(self):
        line = self.native()
        for code in (errno.EPERM, errno.EACCES, errno.EROFS):
            with self.subTest(errno.errorcode[code]):
                exc, calls = self.sync_with(line, mkdir=code)
                self.assertIsInstance(exc, git_land.GitWriteDenied)
                text = str(exc)
                self.assertIn("git switch -c session/codex-git-fixture", text)
                self.assertIn(f"worktree: {self.detached}", text)
                self.assertIn(line, text)
                self.assertIn(f"write probe: mkdir {self.sessions}: {os.strerror(code)}", text)
                self.assertEqual(calls["mkdir"], [self.sessions])
                self.assertEqual(calls["rmdir"], [])
                self.assertFalse(self.sessions.exists())

    def test_plan_branch_creation_missing_directory_is_probed(self):
        self.commit(self.primary, "specification/plans/metrics.md", "plan\n")
        line = self.native("plan/metrics")
        plans = self.common / "refs" / "heads" / "plan"
        run(self.primary, "pack-refs", "--all")
        shutil.rmtree(plans, ignore_errors=True)
        handler = lambda r, args: completed(err=line + "\n") if args[0] == "branch" else None
        with (
            intercept(handler),
            probe_os(errno.EPERM) as calls,
            self.assertRaises(git_land.GitWriteDenied) as caught,
        ):
            git_land.sync(self.session, "plan/metrics", create=True)
        self.assertIn(f"write probe: mkdir {plans}: Operation not permitted", str(caught.exception))
        self.assertEqual(calls["mkdir"], [plans])

    def test_unheld_update_ref_missing_directory_with_outer_prefix(self):
        self.commit(self.session, "src.txt", "task\n")
        run(self.primary, "pack-refs", "--all")
        shutil.rmtree(self.common / "refs" / "heads" / "plan", ignore_errors=True)
        line = self.native("plan/x", prefix="update_ref failed for ref 'refs/heads/plan/x': ")
        handler = lambda r, args: completed(err=line + "\n") if args[0] == "update-ref" else None
        with (
            intercept(handler),
            probe_os(errno.EACCES) as calls,
            self.assertRaises(git_land.GitWriteDenied) as caught,
        ):
            git_land.land(self.session, "plan/x")
        self.assertIn("git update-ref refs/heads/plan/x", str(caught.exception))
        self.assertIn(
            f"write probe: mkdir {self.common}/refs/heads/plan: Permission denied",
            str(caught.exception),
        )
        self.assertEqual(len(calls["mkdir"]), 1)

    def assert_blocked(self, exc, calls, mkdirs, text=None):
        self.assertIsInstance(exc, git_land.Blocked)
        self.assertNotIsInstance(exc, git_land.GitWriteDenied)
        self.assertEqual(len(calls["mkdir"]), mkdirs)
        if text:
            self.assertIn(text, str(exc))

    def test_probe_outcomes_other_than_denial_are_blocked(self):
        line = self.native()
        exc, calls = self.sync_with(line, mkdir=errno.ENOSPC)
        self.assert_blocked(exc, calls, 1, os.strerror(errno.ENOSPC))
        exc, calls = self.sync_with(line, mkdir=errno.EEXIST)
        self.assert_blocked(exc, calls, 1, "write probe: mkdir")
        exc, calls = self.sync_with(line)
        self.assert_blocked(
            exc, calls, 1, f"created and removed {self.sessions}; not a write denial"
        )
        self.assertEqual(calls["rmdir"], [self.sessions])
        self.assertFalse(self.sessions.exists())

    def test_rmdir_failure_leaves_named_directory(self):
        exc, calls = self.sync_with(self.native(), rmdir=errno.EBUSY)
        self.assert_blocked(exc, calls, 1, "empty directory is left")
        self.assertIn(str(self.sessions), str(exc))
        self.assertTrue(self.sessions.is_dir())

    def test_existing_parent_runs_no_mkdir(self):
        self.sessions.mkdir()
        exc, calls = self.sync_with(self.native(), mkdir=errno.EPERM)
        self.assert_blocked(exc, calls, 0, "now exists")

    def test_rejected_paths_run_no_mkdir(self):
        paths = {
            "outside refs": f"{self.base}/elsewhere/refs/heads/session/64da",
            "outside common": f"{self.common}/objects/session/64da",
            "dot-dot": f"{self.common}/refs/heads/../session/64da",
            "relative": "refs/heads/session/64da",
            "empty component": f"{self.common}/refs/heads//session/64da",
            "no ref components": f"{self.common}/refs/",
        }
        for name, path in paths.items():
            with self.subTest(name):
                exc, calls = self.sync_with(self.native(path=path), mkdir=errno.EPERM)
                self.assert_blocked(exc, calls, 0, "write probe: not run")

    def test_symlinked_components_run_no_mkdir(self):
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        heads = self.common / "refs" / "heads"
        moved = self.base / "heads-real"
        heads.rename(moved)
        heads.symlink_to(moved)
        exc, calls = self.sync_with(self.native(), mkdir=errno.EPERM)
        self.assert_blocked(exc, calls, 0, "not a real directory")
        heads.unlink()
        moved.rename(heads)
        (heads / "session").symlink_to(elsewhere)
        exc, calls = self.sync_with(
            self.native(path=f"{self.common}/refs/heads/session/deeper/64da"), mkdir=errno.EPERM
        )
        self.assert_blocked(exc, calls, 0, "not a real directory")

    def test_inspection_error_runs_no_mkdir(self):
        real = Path.lstat

        def lstat(path):
            if path == self.common / "refs" / "heads":
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return real(path)

        with mock.patch.object(Path, "lstat", lstat):
            exc, calls = self.sync_with(self.native(), mkdir=errno.EPERM)
        self.assert_blocked(exc, calls, 0, "cannot inspect")

    def test_failed_common_directory_probe_runs_no_mkdir(self):
        state = {"failed": False}

        def handler(root, args):
            if args[:2] == ("switch", "-c"):
                state["failed"] = True
                return completed(err=self.native() + "\n")
            if state["failed"] and "--git-common-dir" in args:
                return completed(err="fatal: not a git repository\n")
            return None

        with intercept(handler), probe_os(errno.EPERM) as calls:
            with self.assertRaises(git_land.Blocked) as caught:
                git_land.sync(self.detached, "main")
        self.assert_blocked(caught.exception, calls, 0, "could not be resolved")

    def test_mixed_and_stdout_output_run_no_mkdir(self):
        line = self.native()
        cases = {
            "extra stderr": completed(err=f"{line}\nerror: hook declined\n"),
            "stdout and stderr": completed(out="progress\n", err=line + "\n"),
            "stdout only": completed(out=line + "\n"),
        }
        for name, outcome in cases.items():
            with self.subTest(name):
                exc, calls = self.sync_with(outcome, mkdir=errno.EPERM)
                self.assert_blocked(exc, calls, 0)

    def test_shape_at_rebase_and_merge_is_blocked_without_probe(self):
        self.commit(self.primary, "specification/other.md", "other\n")
        self.commit(self.session, "specification/plan.md", "mine\n")
        line = self.native("claude/session") + "\n"
        with (
            intercept(lambda r, args: completed(err=line) if args == ("rebase", "main") else None),
            probe_os(errno.EPERM) as calls,
            self.assertRaises(git_land.Blocked) as caught,
        ):
            git_land.land(self.session, "main")
        self.assert_blocked(caught.exception, calls, 0)
        holder = self.base / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        self.commit(self.session, "src.txt", "task\n")
        with (
            intercept(
                lambda r, args: completed(err=line) if args[:2] == ("merge", "--ff-only") else None
            ),
            probe_os(errno.EPERM) as calls,
            self.assertRaises(git_land.Blocked) as caught,
        ):
            git_land.land(self.session, "plan/x")
        self.assert_blocked(caught.exception, calls, 0)

    def test_path_through_an_unrelated_symlink_to_the_common_directory_is_rejected(self):
        link = self.base / "link"
        link.symlink_to(self.common)
        line = self.native(path=f"{link}/refs/heads/session/64da")
        handler = lambda r, args: (
            completed(err=line + "\n") if args[:2] == ("switch", "-c") else None
        )
        with intercept(handler), probe_os(errno.EPERM) as calls:
            with self.assertRaises(git_land.Blocked) as caught:
                git_land.sync(self.detached, "main")
        self.assert_blocked(caught.exception, calls, 0, "write probe: not run")


class RemedyTests(Fixture):
    """The final `REMEDY: <actor>: <text>` stderr line at the listed refusal sites."""

    def cli(self, root, argv):
        old = os.getcwd()
        os.chdir(root)
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                code = git_land.main(argv)
        finally:
            os.chdir(old)
        return code, err.getvalue()

    def remedies(self, err):
        return [line for line in err.splitlines() if line.startswith("REMEDY:")]

    def lock_line(self, ref):
        return (
            f"fatal: cannot lock ref 'refs/heads/{ref}': "
            f"Unable to create '{self.primary}/.git/refs/heads/{ref}.lock': Operation not permitted"
        )

    def test_g1_write_denial_in_land_and_sync_ends_with_operator_remedy(self):
        self.commit(self.session, "src.txt", "task\n")
        denied = lambda root, args: (
            completed(err=self.lock_line("plan/x") + "\n") if args[0] == "update-ref" else None
        )
        with intercept(denied):
            code, err = self.cli(self.session, ["land", "plan/x"])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("GIT WRITE DENIED:"), err)
        last = err.splitlines()[-1]
        self.assertTrue(last.startswith("REMEDY: operator:"), err)
        self.assertIn(f"`bun run git:land plan/x --worktree {self.session}`", last)
        self.assertIn(str(self.primary), last)
        detached = Path(self.temp.name).resolve() / "detached"
        run(self.primary, "worktree", "add", "--detach", str(detached), "main")
        switch = lambda root, args: (
            completed(err=self.lock_line("session/detached") + "\n")
            if args[:2] == ("switch", "-c")
            else None
        )
        with intercept(switch):
            code, err = self.cli(detached, ["sync", "main"])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("GIT WRITE DENIED:"), err)
        last = err.splitlines()[-1]
        self.assertTrue(last.startswith("REMEDY: operator:"), err)
        self.assertIn(f"`bun run git:sync main --worktree {detached}`", last)
        self.assertIn(str(self.primary), last)

    def denied_land(self, root, argv):
        denied = lambda r, args: (
            completed(err=self.lock_line("main") + "\n")
            if args[0] in ("update-ref", "merge")
            else None
        )
        with intercept(denied):
            return self.cli(root, argv)

    def spaced_session(self):
        spaced = Path(self.temp.name).resolve() / "my session"
        run(self.primary, "worktree", "add", "-b", "session/spaced", str(spaced), "main")
        return spaced

    def test_g1_remedy_from_the_primary_has_exactly_one_worktree_option(self):
        self.commit(self.session, "specification/a.txt", "a\n", "x plan: a")
        for given in (["--worktree", "session"], ["--worktree=session"], ["--work", "session"]):
            with self.subTest(given=given):
                code, err = self.denied_land(self.primary, ["land", "main", "--final", *given])
                self.assertEqual(code, 1, err)
                self.assertTrue(err.startswith("GIT WRITE DENIED:"), err)
                last = err.splitlines()[-1]
                self.assertTrue(last.startswith("REMEDY: operator:"), last)
                self.assertIn(f"`bun run git:land main --final --worktree {self.session}`", last)
                self.assertEqual(last.count("--work"), 1, last)

    def test_g1_remedy_quotes_a_root_with_a_space(self):
        spaced = self.spaced_session()
        self.commit(spaced, "specification/a.txt", "a\n", "x plan: a")
        code, err = self.denied_land(spaced, ["land", "main"])
        self.assertEqual(code, 1, err)
        self.assertIn(f"`bun run git:land main --worktree '{spaced}'`", err.splitlines()[-1])

    def test_g2_remedy_quotes_a_root_with_a_space(self):
        spaced = self.spaced_session()
        self.commit(spaced, "src.txt", "task\n")
        code, err = self.cli(spaced, ["land", "main"])
        self.assertEqual(code, 1, err)
        self.assertIn(
            f"`bun run git:land main --maintainer-approved --worktree '{spaced}'`",
            err.splitlines()[-1],
        )

    def test_g2_non_specification_paths_on_main_ask_for_a_decision(self):
        self.commit(self.session, "src.txt", "task\n")
        code, err = self.cli(self.session, ["land", "main"])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("BLOCKED: Landing on main is limited to specification/"))
        last = err.splitlines()[-1]
        self.assertTrue(last.startswith("REMEDY: decision:"), err)
        self.assertIn(
            f"`bun run git:land main --maintainer-approved --worktree {self.session}`", last
        )
        self.assertIn(str(self.primary), last)

    def test_g3_failed_holder_fast_forward_is_an_operator_remedy(self):
        holder = Path(self.temp.name).resolve() / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        self.commit(self.session, "src.txt", "task\n")
        refused = lambda root, args: (
            completed(err="fatal: Not possible to fast-forward, aborting.\n")
            if args[:2] == ("merge", "--ff-only")
            else None
        )
        with intercept(refused):
            code, err = self.cli(self.session, ["land", "plan/x"])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("BLOCKED: Could not fast-forward plan/x"), err)
        last = err.splitlines()[-1]
        self.assertTrue(last.startswith("REMEDY: operator:"), err)
        self.assertIn(f"git -C {holder} status", last)
        self.assertIn(f"`bun run git:land plan/x --worktree {self.session}`", last)
        self.assertIn(str(self.primary), last)

    def test_g4_uncommitted_session_paths_get_an_agent_remedy(self):
        (self.session / "src.txt").write_text("edited\n")
        code, err = self.cli(self.session, ["land", "plan/x"])
        self.assertEqual(code, 1)
        lines = err.splitlines()
        self.assertEqual(
            lines[0], "BLOCKED: Tracked changes are uncommitted; commit your own paths first"
        )
        self.assertEqual(lines[1], f"uncommitted in {self.session}: 1 path(s): src.txt")
        self.assertTrue(lines[-1].startswith("REMEDY: agent:"), err)
        for needle in ("--check-scope", "`bun run git:land plan/x`", str(self.session)):
            self.assertIn(needle, lines[-1])

    def test_g4_truncates_more_than_ten_paths(self):
        names = [f"f{n:02}.txt" for n in range(12)]
        for name in names:
            (self.session / name).write_text("one\n")
            run(self.session, "add", name)
        run(self.session, "commit", "-m", "files")
        for name in names:
            (self.session / name).write_text("two\n")
        code, err = self.cli(self.session, ["land", "plan/x"])
        self.assertEqual(code, 1)
        line = err.splitlines()[1]
        self.assertIn("12 path(s):", line)
        self.assertTrue(line.endswith("(+2 more)"), line)
        self.assertIn("f09.txt", line)
        self.assertNotIn("f10.txt", line)

    def test_g4_other_require_clean_callers_print_no_remedy(self):
        holder = Path(self.temp.name).resolve() / "holder"
        run(self.primary, "worktree", "add", str(holder), "plan/x")
        (holder / "src.txt").write_text("edited\n")
        code, err = self.cli(holder, ["release"])
        self.assertEqual(code, 1)
        self.assertEqual(
            err.strip(), "BLOCKED: Tracked changes are uncommitted; commit your own paths first"
        )

    def test_g5_hard_stop_is_an_operator_remedy(self):
        err = git_land._hard_stop("detail", self.session, "reason")
        self.assertEqual(err.remedy[0], "operator")
        self.assertIn("<root>", err.remedy[1])
        self.assertIn("git -C <root> status", err.remedy[1])

    def test_unlisted_refusals_print_no_remedy(self):
        code, err = self.cli(self.primary, ["land", "plan/x"])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("BLOCKED: On shared branch"), err)
        self.assertEqual(self.remedies(err), [])


def invoke(cwd, argv):
    """Run `git_land.main(argv)` in-process from CWD; return (exit code, stdout, stderr)."""
    old = os.getcwd()
    os.chdir(cwd)
    try:
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = git_land.main(argv)
    finally:
        os.chdir(old)
    return code, out.getvalue(), err.getvalue()


class WorktreeOptionTests(Fixture):
    """`--worktree SPEC` on sync, land and release, run from another checkout."""

    def fixture(self):
        other = Fixture()
        other.setUp()
        self.addCleanup(other.tearDown)
        return other

    def add(self, path, branch=None, at="main", detach=False):
        args = ["worktree", "add"]
        if detach:
            args.append("--detach")
        if branch:
            args += ["-b", branch]
        run(self.primary, *args, str(path), at)
        return path

    def snapshot(self):
        records = run(self.primary, "worktree", "list", "--porcelain")
        paths = [
            Path(l[len("worktree ") :]) for l in records.splitlines() if l.startswith("worktree ")
        ]
        status = {str(p): run(p, "status", "--porcelain") for p in paths if p.is_dir()}
        return run(self.primary, "for-each-ref"), records, status

    def normalise(self, text, base, head):
        return (
            text.replace(str(base), "<base>").replace(head, "<head>").replace(head[:12], "<head>")
        )

    def test_every_form_lands_like_running_inside_the_session(self):
        inside = self.fixture()
        inside.commit(inside.session, "specification/a.txt", "a\n", "x plan: a")
        code, out, err = invoke(inside.session, ["land", "main"])
        self.assertEqual(code, 0, err)
        expected = self.normalise(
            out, inside.primary.parent, run(inside.primary, "rev-parse", "main")
        )
        self.assertIn("OK: landed 1 commit(s) on main in <base>/repo at <head>", expected)
        forms = ("session", "claude/session", "refs/heads/claude/session", None, "../session")
        for form in forms:
            with self.subTest(form=form):
                fx = self.fixture()
                head = fx.commit(fx.session, "specification/a.txt", "a\n", "x plan: a")
                spec = str(fx.session) if form is None else form
                code, out, err = invoke(fx.primary, ["land", "main", "--worktree", spec])
                self.assertEqual(code, 0, err)
                self.assertEqual(
                    run(fx.primary, "rev-parse", "main"), run(fx.session, "rev-parse", "HEAD")
                )
                self.assertEqual(run(fx.primary, "rev-parse", "main"), head)
                self.assertEqual(run(fx.primary, "status", "--porcelain"), "")
                self.assertEqual(run(fx.primary, "branch", "--show-current"), "main")
                first, _, rest = out.partition("\n")
                self.assertEqual(first, f"worktree: {fx.session} (claude/session)")
                base, main = fx.primary.parent, run(fx.primary, "rev-parse", "main")
                self.assertEqual(self.normalise(rest, base, main), expected)

    def test_relative_path_resolves_against_the_invoking_root(self):
        self.commit(self.session, "specification/a.txt", "a\n", "x plan: a")
        code, out, err = invoke(
            self.primary / "specification", ["land", "main", "--worktree", "../session"]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith(f"worktree: {self.session} (claude/session)\n"))
        self.assertEqual(
            run(self.primary, "rev-parse", "main"), run(self.session, "rev-parse", "HEAD")
        )

    def test_final_marker_and_attribution_go_to_the_named_worktree(self):
        self.commit(self.session, "specification/a.txt", "a\n", "x plan: a")
        code, out, err = invoke(self.primary, ["land", "main", "--final", "--worktree", "session"])
        self.assertEqual(code, 0, err)
        session_git = Path(run(self.session, "rev-parse", "--absolute-git-dir"))
        self.assertTrue((session_git / git_land.DONE_MARKER).exists())
        self.assertEqual((session_git / git_land.PLANS_MARKER).read_text(), "x\n")
        for marker in (git_land.DONE_MARKER, git_land.PLANS_MARKER):
            self.assertFalse((self.primary / ".git" / marker).exists())

    def test_sync_names_a_session_branch_in_a_detached_worktree(self):
        detached = self.add(self.primary.parent / "detached", detach=True)
        head = run(self.primary, "rev-parse", "HEAD")
        code, out, err = invoke(self.primary, ["sync", "main", "--worktree", "detached"])
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith(f"worktree: {detached} (detached)\n"), out)
        self.assertEqual(git_land.current_branch(detached), "session/detached")
        self.assertEqual(run(self.primary, "branch", "--show-current"), "main")
        self.assertEqual(run(self.primary, "rev-parse", "HEAD"), head)
        self.assertEqual(run(self.primary, "status", "--porcelain"), "")

    def test_release_frees_the_named_worktrees_shared_branch(self):
        holder = self.add(self.primary.parent / "holder", branch=None, at="plan/x")
        self.assertEqual(git_land.holders(self.primary)["plan/x"], holder)
        head = run(self.primary, "rev-parse", "HEAD")
        files = run(holder, "ls-files", "-s")
        code, out, err = invoke(self.primary, ["release", "--worktree", "holder"])
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[-1], "OK: released plan/x (HEAD detached)")
        self.assertNotIn("plan/x", git_land.holders(self.primary))
        self.assertEqual(run(self.primary, "branch", "--show-current"), "main")
        self.assertEqual(run(self.primary, "rev-parse", "HEAD"), head)
        self.assertEqual(run(holder, "ls-files", "-s"), files)
        self.assertEqual(run(holder, "status", "--porcelain"), "")

    def assert_refused(self, argv, message, cwd=None):
        before = self.snapshot()
        code, out, err = invoke(cwd or self.primary, argv)
        self.assertEqual(code, 1, err)
        self.assertRegex(err, message)
        self.assertTrue(err.startswith("BLOCKED:"), err)
        self.assertNotIn("worktree:", out)
        self.assertEqual(self.snapshot(), before)
        return err

    def test_unmatched_values_are_refused(self):
        other = self.primary.parent / "other"
        other.mkdir()
        run(other, "init", "-b", "main")
        (other / "sub").mkdir()
        no_match = r"No worktree of this repository matches '.*'; run bun run git:status"
        self.assert_refused(
            ["land", "main", "--worktree", ""], r"--worktree needs a path, folder name or branch"
        )
        self.assert_refused(["land", "main", "--worktree", "  "], r"--worktree needs a path")
        for spec in ("nosuch", str(other / "sub"), "~nosuchuser-xyz/session"):
            with self.subTest(spec=spec):
                self.assert_refused(["land", "main", "--worktree", spec], no_match)

    def test_same_folder_name_in_two_parents_is_ambiguous(self):
        a = self.add(self.primary.parent / "a" / "dup", branch="session/dup-a")
        b = self.add(self.primary.parent / "b" / "dup", branch="session/dup-b")
        err = self.assert_refused(
            ["land", "main", "--worktree", "dup"],
            "'dup' matches several worktrees: .*; pass the absolute path",
        )
        self.assertIn(f"{a} (session/dup-a), {b} (session/dup-b);", err)

    def test_folder_name_and_branch_matching_different_worktrees_is_ambiguous(self):
        folder = self.add(self.primary.parent / "topic", branch="session/t")
        branch = self.add(self.primary.parent / "elsewhere", branch="topic")
        err = self.assert_refused(
            ["land", "main", "--worktree", "topic"], "'topic' matches several worktrees"
        )
        self.assertIn(f"{folder} (session/t)", err)
        self.assertIn(f"{branch} (topic)", err)

    def test_missing_worktrees_are_refused_and_live_namesakes_win(self):
        gone = self.add(self.primary.parent / "gone", branch="session/gone")
        shutil.rmtree(gone)
        locked = self.add(self.primary.parent / "locked", branch="session/locked")
        run(self.primary, "worktree", "lock", str(locked))
        shutil.rmtree(locked)
        for path in (gone, locked):
            for spec in (path.name, str(path)):
                with self.subTest(spec=spec):
                    self.assert_refused(
                        ["land", "main", "--worktree", spec],
                        f"Worktree {path} is missing on disk; run git worktree prune or pass another worktree",
                    )
        stale = self.add(self.primary.parent / "b" / "dup", branch="session/dup-b")
        live = self.add(self.primary.parent / "a" / "dup", branch="session/dup-a")
        shutil.rmtree(stale)
        code, out, err = invoke(self.primary, ["sync", "main", "--worktree", "dup"])
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith(f"worktree: {live} (session/dup-a)\n"), out)

    def test_the_target_holder_is_refused_not_reported_as_done(self):
        for argv in (
            ["land", "main", "--worktree", str(self.primary)],
            ["land", "main", "--worktree", "main"],
            ["sync", "main", "--worktree", "."],
        ):
            with self.subTest(argv=argv):
                err = self.assert_refused(argv, f"{self.primary} holds main; ")
                self.assertNotIn("OK:", err)

    def test_commands_without_the_option_are_unchanged(self):
        code, out, err = invoke(self.primary, ["land", "main"])
        self.assertEqual((code, out.strip(), err), (0, "OK: on main; nothing to land", ""))
        code, out, err = invoke(self.primary, ["sync", "main"])
        self.assertEqual((code, out.strip(), err), (0, "OK: already on main", ""))


@unittest.skipIf(os.geteuid() == 0, "mode bits do not restrict the superuser")
class RealMissingRefDirectoryTests(Fixture):
    init_args = files_backend_args()
    resolve_base = False

    def test_unwritable_refs_heads_is_denied_through_real_git_and_probe(self):
        detached = Path(self.temp.name) / "codex" / "64da" / "fixture"
        run(self.primary, "worktree", "add", "--detach", str(detached), "main")
        heads = self.primary / ".git" / "refs" / "heads"
        before = run(self.primary, "branch", "--format=%(refname:short)")
        heads.chmod(0o555)
        try:
            old = os.getcwd()
            os.chdir(detached)
            try:
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                    code = git_land.main(["sync", "main"])
            finally:
                os.chdir(old)
            text = err.getvalue()
            self.assertEqual(code, 1, text)
            self.assertTrue(text.startswith("GIT WRITE DENIED:"), text)
            self.assertIn("write probe: mkdir", text)
            self.assertIn(os.path.join("refs", "heads", "session"), text)
            self.assertFalse((heads / "session").exists())
            self.assertIsNone(git_land.current_branch(detached))
        finally:
            heads.chmod(0o755)
        self.assertEqual(run(self.primary, "branch", "--format=%(refname:short)"), before)


EVIDENCE = '{"version": 1, "required_checks": [], "optional_checks": []}\n'


class PullRequestLaneTests(Fixture):
    """The pull-request lane: `.github/pr-evidence.json` in the tree of local `main`."""

    def setUp(self):
        super().setUp()
        self.commit(self.primary, ".github/pr-evidence.json", EVIDENCE, "activate pull requests")
        run(self.session, "merge", "--ff-only", "main")

    def state(self):
        log = self.primary / ".git" / git_land.INTEGRATIONS
        return (
            run(self.primary, "rev-parse", "main"),
            run(self.primary, "status", "--porcelain"),
            log.exists(),
        )

    def quoted(self):
        import shlex

        return shlex.quote(str(self.primary))

    def test_pr_lane_detection_reads_only_the_tree_of_local_main(self):
        self.assertTrue(git_land.pr_lane(self.session))
        empty = Path(self.temp.name).resolve() / "empty"
        empty.mkdir()
        run(empty, "init", "-b", "main")
        self.assertFalse(git_land.pr_lane(empty))
        private = Fixture()
        private.setUp()
        self.addCleanup(private.tearDown)
        self.assertFalse(git_land.pr_lane(private.session))
        (private.primary / ".github").mkdir()
        (private.primary / ".github/pr-evidence.json").write_text(EVIDENCE)
        self.assertFalse(git_land.pr_lane(private.primary))  # working tree only
        run(private.session, "switch", "-c", "claude/evidence")
        private.commit(private.session, ".github/pr-evidence.json", EVIDENCE)
        self.assertFalse(git_land.pr_lane(private.session))  # session branch only

    def test_land_main_is_refused_for_every_kind_of_commit_and_approval(self):
        for path, text in (("specification/plan.md", "revised\n"), ("src.txt", "changed\n")):
            head = self.commit(self.session, path, text)
            before = self.state()
            for extra in ([], ["--maintainer-approved"], ["--final"], ["--no-cleanup"]):
                code, out, err = invoke(self.session, ["land", "main", *extra])
                self.assertEqual(code, 1, err)
                self.assertTrue(err.startswith("BLOCKED: main changes only through pull requests"))
                last = err.splitlines()[-1]
                self.assertTrue(last.startswith("REMEDY: operator:"), err)
                self.assertIn(f"push claude/session at {head} ", last)
                self.assertTrue(
                    last.endswith(f"`git -C {self.quoted()} pull --ff-only origin main`"), last
                )
                self.assertEqual(self.state(), before)
            with self.assertRaises(git_land.Blocked):
                git_land.land(self.session, "main", approved=True)

    def test_pinned_publication_is_refused_naming_the_plan_branch(self):
        plan = run(self.primary, "rev-parse", "plan/x")
        main = run(self.primary, "rev-parse", "main")
        before = self.state()
        code, out, err = invoke(
            self.session,
            [
                "land",
                "main",
                "--ff-only",
                "--maintainer-approved",
                "--from-plan",
                "plan/x",
                "--expect-plan",
                plan,
                "--expect-main",
                main,
                "--expect-main-holder",
                "primary",
            ],
        )
        self.assertEqual(code, 1, err)
        self.assertTrue(err.startswith("BLOCKED: main changes only through pull requests"))
        self.assertIn(f"push plan/x at {plan} ", err.splitlines()[-1])
        self.assertEqual(self.state(), before)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_detached_worktree_gets_a_session_branch_then_is_refused(self):
        detached = Path(self.temp.name).resolve() / "detached"
        run(self.primary, "worktree", "add", "--detach", str(detached), "main")
        before = self.state()
        code, out, err = invoke(detached, ["land", "main", "--maintainer-approved"])
        self.assertEqual(code, 1, err)
        self.assertEqual(run(detached, "branch", "--show-current"), "session/detached")
        self.assertIn("push session/detached at ", err.splitlines()[-1])
        self.assertEqual(self.state(), before)

    def test_create_makes_a_plan_branch_before_the_plan_exists_on_main(self):
        report = git_land.sync(self.session, "plan/fresh", create=True)
        self.assertIn("created plan/fresh at main", report)
        self.assertEqual(
            run(self.primary, "rev-parse", "plan/fresh"), run(self.primary, "rev-parse", "main")
        )

    def test_create_refuses_an_archived_plan(self):
        archive = self.primary / "specification/plans/archive"
        archive.mkdir(parents=True)
        (archive / "old.md").write_text("# Old\n")
        run(self.primary, "add", "--", "specification/plans/archive/old.md")
        run(self.primary, "commit", "-m", "archive")
        with self.assertRaisesRegex(git_land.Blocked, "archive/old.md"):
            git_land.sync(self.session, "plan/old", create=True)
        self.assertNotIn(
            "plan/old", run(self.primary, "branch", "--format=%(refname:short)").split()
        )

    def test_private_lane_still_refuses_a_missing_plan_file(self):
        private = Fixture()
        private.setUp()
        self.addCleanup(private.tearDown)
        with self.assertRaisesRegex(git_land.Blocked, "has no specification/plans/typo.md"):
            git_land.sync(private.session, "plan/typo", create=True)

    def test_plan_and_main_syncs_behave_as_in_the_private_lane(self):
        self.assertIn("already contains main", git_land.sync(self.session, "main"))
        git_land.sync(self.session, "plan/x")
        head = self.commit(self.session, "src.txt", "task\n", "x T1: task")
        self.assertIn("landed 1 commit", git_land.land(self.session, "plan/x"))
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), head)

    def test_sync_notes_a_main_that_is_behind_origin_only_when_it_is(self):
        note = "NOTE: local main is behind origin/main"
        self.assertNotIn(note, git_land.sync(self.session, "main"))
        main = run(self.primary, "rev-parse", "main")
        run(self.primary, "update-ref", "refs/remotes/origin/main", main)
        self.assertNotIn(note, git_land.sync(self.session, "main"))
        run(self.session, "switch", "-c", "claude/ahead")
        ahead = self.commit(self.session, "other.txt", "o\n", "remote work")
        run(self.session, "switch", "claude/session")
        run(self.primary, "update-ref", "refs/remotes/origin/main", ahead)
        for report in (
            git_land.sync(self.session, "main"),
            git_land.sync(self.session, "plan/new", create=True),
        ):
            self.assertIn(
                f"{note}; the maintainer updates it with git -C {self.quoted()} pull", report
            )
        self.assertNotIn(note, git_land.sync(self.session, "plan/new", create=True))

    def test_private_lane_prints_no_stale_main_note(self):
        private = Fixture()
        private.setUp()
        self.addCleanup(private.tearDown)
        run(private.session, "switch", "-c", "claude/other")
        ahead = private.commit(private.session, "other.txt", "o\n")
        run(private.primary, "update-ref", "refs/remotes/origin/main", ahead)
        self.assertNotIn("NOTE: local main", git_land.sync(private.session, "main"))

    def remedy_line(self, text, primary):
        with mock.patch.object(git_land, "_worktree_records", **primary):
            with redirect_stderr(io.StringIO()) as err:
                git_land._print_remedy(("operator", text), ["land", "main"], self.session)
        return err.getvalue().strip()

    def test_qprimary_expands_to_the_quoted_primary_or_a_literal(self):
        import shlex

        line = self.remedy_line(
            "git -C <qprimary> pull; <primary>", {"return_value": [{"worktree": "/a b/it's"}]}
        )
        text = line.removeprefix("REMEDY: operator: ")
        self.assertEqual(shlex.split(text.split(";")[0])[2], "/a b/it's")
        self.assertTrue(text.endswith("; /a b/it's"))
        failed = self.remedy_line(
            "git -C <qprimary> pull; <primary>", {"side_effect": git_land.Blocked("no")}
        )
        self.assertEqual(
            failed, "REMEDY: operator: git -C <primary checkout> pull; the primary checkout"
        )
        plain = self.remedy_line("run <cmd> in <root>", {"return_value": [{"worktree": "/p"}]})
        self.assertEqual(plain, f"REMEDY: operator: run bun run git:land main in {self.session}")


GITHUB_FILES = {
    ".github/pr-evidence.json": json.dumps(
        {"version": 1, "required_checks": ["verify"], "optional_checks": ["lint"]}
    ),
    ".github/MAINTAINERS": "mona mona@example.com\n",
    ".github/CODEOWNERS": "/protected/ @mona\n",
}
VERIFIER = Path(git_land.__file__).resolve().parents[3] / "templates/github/verify_merge.py"
INDEX_HEAD = (
    "| Plan | Status | Authors | Reviewer | Description |\n| --- | --- | --- | --- | --- |\n"
)


class LaneRefreshFixture(PlanFixture):
    """A plan repository with the PR-Evidence files on `main`, and helpers for refresh checks."""

    def activate_pull_requests(self):
        for name, text in GITHUB_FILES.items():
            path = self.primary / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        run(self.primary, "add", "--", ".github")
        run(self.primary, "commit", "-m", "activate pull requests")
        run(self.session, "merge", "--ff-only", "main")
        run(self.primary, "branch", "-f", "plan/x", "main")

    def setUp(self):
        super().setUp()
        self.activate_pull_requests()

    def cli(self, root, *args):
        return subprocess.run(
            [sys.executable, str(Path(git_land.__file__).resolve()), *args],
            cwd=root,
            capture_output=True,
            text=True,
        )

    def refresh(self, plan, main, name="refresh"):
        root = Path(self.temp.name).resolve() / name
        run(self.primary, "worktree", "add", "-b", f"session/{name}", str(root), "main")
        return self.cli(
            root,
            "sync",
            "plan/x",
            "--refresh-from-main",
            "--maintainer-approved",
            "--expect-plan",
            plan,
            "--expect-main",
            main,
        )

    def plan_commit(self, message, status=None, archive=False):
        """Commit a change to plan x's text and index row on the session; move plan/x to it."""
        path = self.session / "specification/plans/x.md"
        index = path.parent / "README.md"
        old = run(self.primary, "rev-parse", "plan/x")
        run(self.session, "merge", "--ff-only", old)
        if archive:
            text = self.review.substitute_metadata(path.read_text(), status="archived")
            text = text.replace(
                "**Implementation verified by:** — | **Implementation verified:** —",
                "**Implementation verified by:** Closer (Model) | **Implementation verified:** 2026-11-16T00:00:00Z",
            )
            (path.parent / "archive").mkdir()
            path.rename(path.parent / "archive/x.md")
            (path.parent / "archive/x.md").write_text(text)
            index.write_text(
                index.read_text()
                .replace("(x.md)", "(archive/x.md)")
                .replace("| ready |", "| archived |")
            )
            names = ["x.md", "archive/x.md", "README.md"]
        else:
            path.write_text(self.review.substitute_metadata(path.read_text(), status=status))
            index.write_text(index.read_text().replace("| ready |", f"| {status} |"))
            names = ["x.md", "README.md"]
        run(self.session, "add", "--", *[f"specification/plans/{n}" for n in names])
        run(self.session, "commit", "-m", message)
        new = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", new, old)
        return new

    def main_row(self, name="y"):
        index = self.primary / "specification/plans/README.md"
        index.write_text(
            index.read_text() + f"| [{name}]({name}.md) | draft | A (M) | — | {name} |\n"
        )
        run(self.primary, "add", "--", "specification/plans/README.md")
        run(self.primary, "commit", "-m", f"docs: add plan {name}")
        return run(self.primary, "rev-parse", "main")

    def candidate(self, plan_path, base, head):
        plan_text = run(self.primary, "show", f"{head}:{plan_path}")
        digest = re.search(r"^\*\*Verified hash:\*\*\s*(\S+)", plan_text, re.M).group(1)
        lines = [
            "PR-Evidence: v1",
            "Repository: o/r",
            "Pull-Request: 7",
            "Issue: none",
            f"Plan: {plan_path} {digest}",
            f"Base: {base}",
            f"Head: {head}",
            "Governance-Pin: not yet adopted",
            f"Review: Claude Code (claude-opus-5-5) at {head}",
            "Code-Owner-Review: not required",
            "Check: verify PASS https://example.test/run/1",
            "Check: lint NOT RUN: no linter yet",
        ]
        evidence = Path(self.temp.name) / "evidence.txt"
        evidence.write_text("\n".join(lines) + "\n")
        return subprocess.run(
            [
                sys.executable,
                str(VERIFIER),
                "candidate",
                "--base",
                base,
                "--head",
                head,
                "--evidence",
                str(evidence),
            ],
            cwd=self.primary,
            capture_output=True,
            text=True,
        )

    def assert_refreshed(self, old_plan, main):
        merged = run(self.primary, "rev-parse", "plan/x")
        self.assertEqual(
            run(self.primary, "rev-list", "--parents", "-n", "1", merged).split()[1:],
            [old_plan, main],
        )
        return merged


class RefreshReconcileTests(LaneRefreshFixture):
    def test_refresh_with_main_advanced_passes_the_candidate_check(self):
        plan = self.plan_commit("x T1: work", "implemented")
        main = self.commit(self.primary, "main-only.txt", "main\n", "docs: main moves")
        result = self.refresh(plan, main)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK: refreshed", result.stdout)
        merged = self.assert_refreshed(plan, main)
        check = self.candidate("specification/plans/x.md", main, merged)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def conflicting_index(self, status="implemented", archive=False):
        plan = self.plan_commit(
            "x T1: work" if not archive else "x closure: archive", status, archive
        )
        main = self.main_row()
        conflict = subprocess.run(
            ["git", "-C", str(self.primary), "merge-tree", "--write-tree", plan, main],
            capture_output=True,
            text=True,
        )
        self.assertEqual(conflict.returncode, 1, "fixture must conflict on the index")
        return plan, main

    def assert_reconciled(self, plan_path, old_plan, main, name):
        result = self.refresh(old_plan, main, name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        merged = self.assert_refreshed(old_plan, main)
        index = run(self.primary, "show", f"{merged}:specification/plans/README.md")
        self.assertIn("| [y](y.md) | draft | A (M) | — | y |", index)
        plan_row = next(
            l
            for l in run(
                self.primary, "show", f"{old_plan}:specification/plans/README.md"
            ).splitlines()
            if "[x]" in l
        )
        self.assertIn(plan_row, index.splitlines())
        check = self.candidate(plan_path, main, merged)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("reconciles specification/plans/README.md", check.stdout)

    def test_refresh_reconciles_an_index_conflict(self):
        plan, main = self.conflicting_index()
        self.assert_reconciled("specification/plans/x.md", plan, main, "reconcile")

    def test_refresh_reconciles_an_index_conflict_after_closure(self):
        plan, main = self.conflicting_index(archive=True)
        self.assert_reconciled("specification/plans/archive/x.md", plan, main, "closed")

    def test_refresh_blocks_when_the_plan_changed_another_row(self):
        index = self.primary / "specification/plans/README.md"
        index.write_text(index.read_text() + "| [y](y.md) | draft | A (M) | — | y |\n")
        run(self.primary, "add", "--", "specification/plans/README.md")
        run(self.primary, "commit", "-m", "docs: add plan y")
        run(self.session, "merge", "--ff-only", "main")
        run(self.primary, "branch", "-f", "plan/x", "main")
        plan = self.plan_commit("x T1: work", "implemented")
        path = self.session / "specification/plans/README.md"
        path.write_text(path.read_text().replace("| draft |", "| ready-for-review |"))
        run(self.session, "add", "--", "specification/plans/README.md")
        run(self.session, "commit", "-m", "x T1: touch y")
        plan = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", plan)
        index.write_text(index.read_text() + "| [z](z.md) | draft | A (M) | — | z |\n")
        run(self.primary, "add", "--", "specification/plans/README.md")
        run(self.primary, "commit", "-m", "docs: add plan z")
        main = run(self.primary, "rev-parse", "main")
        result = self.refresh(plan, main)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("BLOCKED: Refresh cannot reconcile", result.stderr)
        self.assertIn("plan index row for y.md", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)


TASK_GATE = Path(git_land.__file__).resolve().parent / "task_gate.py"
FIX_TEXT = (
    "- [ ] **R{n}** `{path}` `{symbol}` — Resolve the conflict with main in {path}. "
    "Test: the merge with main resolves {path} and `bun run verify` passes.\n"
)


class MainConflictTests(LaneRefreshFixture):
    """Code conflicts with main: refresh blocks, then a reviewed R merge lands and verifies."""

    def plan_text(self, template):
        return template.replace("- Change A", "- Change A\n\n**Must not touch:** `locked.txt`")

    def setUp(self):
        super().setUp()
        self.commit(self.primary, "src.txt", "a\nb\nc\n", "docs: src")
        self.commit(self.primary, "other.txt", "1\n2\n3\n", "docs: other")
        self.commit(self.primary, "locked.txt", "lock\n", "docs: locked")
        run(self.session, "merge", "--ff-only", "main")
        run(self.primary, "branch", "-f", "plan/x", "main")

    def diverge_on_both(self):
        """Plan branch and main edit the same lines of src.txt and other.txt."""
        self.plan_commit("x T1: implement", "implemented")
        self.commit(self.session, "src.txt", "a\nplan b\nc\n", "x T1: edit src")
        self.commit(self.session, "other.txt", "1\nplan 2\n3\n", "x T1: edit other")
        plan = run(self.session, "rev-parse", "HEAD")
        run(self.primary, "update-ref", "refs/heads/plan/x", plan)
        self.commit(self.primary, "src.txt", "a\nmain b\nc\n", "docs: main src")
        main = self.commit(self.primary, "other.txt", "1\nmain 2\n3\n", "docs: main other")
        return plan, main

    def add_review_fixes(self, *entries):
        """Land a `{slug} review:` commit that adds the given (path, symbol) R entries."""
        git_land.sync(self.session, "plan/x")
        path = self.session / "specification/plans/x.md"
        body = "".join(
            FIX_TEXT.format(n=n, path=file, symbol=symbol)
            for n, (file, symbol) in enumerate(entries, 1)
        )
        text = path.read_text().replace(
            "## Plan review history", f"## Review fixes\n\n{body}\n## Plan review history", 1
        )
        path.write_text(text)
        run(self.session, "add", "--", "specification/plans/x.md")
        run(self.session, "commit", "-m", "x review: request main conflict fixes")
        git_land.land(self.session, "plan/x")

    def start_merge(self, root=None):
        root = root or self.session
        subprocess.run(
            ["git", "-C", str(root), "merge", "--no-ff", "--no-commit", "main"],
            capture_output=True,
            text=True,
        )
        return root

    def gate(self, *args, root=None):
        return subprocess.run(
            [sys.executable, str(TASK_GATE), "specification/plans/x.md", *args],
            cwd=root or self.session,
            capture_output=True,
            text=True,
        )

    def resolve(self, subject, extra=None, complete=("R1", "R2")):
        root = self.start_merge()
        (root / "src.txt").write_text("a\nresolved b\nc\n")
        (root / "other.txt").write_text("1\nresolved 2\n3\n")
        for name, text in (extra or {}).items():
            (root / name).write_text(text)
        run(root, "add", "-A")
        for rid in complete:
            done = self.gate(
                "--complete", rid, "--agent", "Agent", "--model", "Model", "--evidence", "merge"
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        run(root, "add", "--", "specification/plans")
        run(root, "commit", "-m", subject)
        return run(root, "rev-parse", "HEAD")

    def candidate_for(self, head):
        return self.candidate(
            "specification/plans/x.md", run(self.primary, "rev-parse", "main"), head
        )

    def test_refresh_blocks_on_code_conflicts_and_lists_every_path(self):
        plan, main = self.diverge_on_both()
        result = self.refresh(plan, main)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("BLOCKED: Refresh merge conflicts in other.txt, src.txt", result.stderr)
        self.assertTrue(
            result.stderr.splitlines()[-1].startswith("REMEDY: decision: record one main-conflict")
        )
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_mixed_conflict_lists_the_index_with_the_code_paths(self):
        plan, main = self.diverge_on_both()
        index = self.primary / "specification/plans/README.md"
        index.write_text(index.read_text() + "| [y](y.md) | draft | A (M) | — | y |\n")
        run(self.primary, "add", "--", "specification/plans/README.md")
        run(self.primary, "commit", "-m", "docs: add plan y")
        main = run(self.primary, "rev-parse", "main")
        result = self.refresh(plan, main)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("specification/plans/README.md", result.stderr)
        self.assertIn("src.txt", result.stderr)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_reviewed_r_merge_lands_with_both_parents_and_verifies(self):
        self.diverge_on_both()
        self.add_review_fixes(("src.txt", "main-conflict"), ("other.txt", "main-conflict"))
        self.start_merge()
        (self.session / "src.txt").write_text("a\nresolved b\nc\n")
        (self.session / "other.txt").write_text("1\nresolved 2\n3\n")
        run(self.session, "add", "-A")
        checked = self.gate("--check-scope", "--task", "R1")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("SCOPE OK: R1", checked.stdout)
        self.assertNotIn("WARNING", checked.stdout)
        for rid in ("R1", "R2"):
            done = self.gate(
                "--complete", rid, "--agent", "Agent", "--model", "Model", "--evidence", "merge"
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        run(self.session, "add", "--", "specification/plans")
        run(self.session, "commit", "-m", "x R1: resolve conflicts with main")
        head = run(self.session, "rev-parse", "HEAD")
        landed = git_land.land(self.session, "plan/x")
        self.assertIn("landed", landed)
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), head)
        parents = run(self.primary, "rev-list", "--parents", "-n", "1", head).split()[1:]
        self.assertEqual(len(parents), 2)
        self.assertEqual(parents[1], run(self.primary, "rev-parse", "main"))
        check = self.candidate_for(head)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn("resolves conflicts under R1", check.stdout)

    def test_the_merge_with_a_task_subject_or_ordinary_entry_fails_the_verifier(self):
        for subject, entries in (
            (
                "x T1: resolve conflicts with main",
                [("src.txt", "main-conflict"), ("other.txt", "main-conflict")],
            ),
            (
                "x R3: resolve conflicts with main",
                [
                    ("src.txt", "main-conflict"),
                    ("other.txt", "main-conflict"),
                    ("src.txt", "ordinary"),
                ],
            ),
        ):
            with self.subTest(subject=subject):
                self.tearDown()
                self.setUp()
                self.diverge_on_both()
                self.add_review_fixes(*entries)
                head = self.resolve(subject, complete=("R1", "R2"))
                check = self.candidate_for(head)
                self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
                self.assertRegex(check.stdout, r"(?m)^FAIL update-merge:")

    def test_resolution_touching_a_denied_path_fails_the_task_gate_scope(self):
        self.diverge_on_both()
        self.add_review_fixes(("src.txt", "main-conflict"), ("other.txt", "main-conflict"))
        self.start_merge()
        (self.session / "src.txt").write_text("a\nresolved b\nc\n")
        (self.session / "other.txt").write_text("1\nresolved 2\n3\n")
        (self.session / "locked.txt").write_text("changed\n")
        run(self.session, "add", "-A")
        checked = self.gate("--check-scope", "--task", "R1")
        self.assertNotEqual(checked.returncode, 0)
        self.assertIn("locked.txt: matches Must not touch", checked.stderr + checked.stdout)

    def test_denied_path_in_the_merge_fails_the_verifier_scope(self):
        self.diverge_on_both()
        self.add_review_fixes(("src.txt", "main-conflict"), ("other.txt", "main-conflict"))
        self.start_merge()
        (self.session / "src.txt").write_text("a\nresolved b\nc\n")
        (self.session / "other.txt").write_text("1\nresolved 2\n3\n")
        (self.session / "locked.txt").write_text("changed\n")
        run(self.session, "add", "-A")
        run(self.session, "commit", "-m", "x R1: resolve conflicts with main")
        check = self.candidate_for(run(self.session, "rev-parse", "HEAD"))
        self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
        self.assertRegex(check.stdout, r"(?m)^FAIL scope: .*locked.txt")

    def test_merge_mode_ignores_what_only_main_brought(self):
        self.diverge_on_both()
        self.commit(
            self.primary, "main-only.ts", "export const x: any = 1;\n", "docs: ts from main"
        )
        self.add_review_fixes(("src.txt", "main-conflict"), ("other.txt", "main-conflict"))
        self.start_merge()
        (self.session / "src.txt").write_text("a\nresolved b\nc\n")
        (self.session / "other.txt").write_text("1\nresolved 2\n3\n")
        run(self.session, "add", "-A")
        checked = self.gate("--check-scope", "--task", "R2")
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn("SCOPE OK: R2 (2 changed path(s), 0 warning(s))", checked.stdout)
        self.assertNotIn("main-only.ts", checked.stdout + checked.stderr)

    def merged_session(self, subject, entries):
        """A session on plan/x that merged main under SUBJECT; return (session, plan tip)."""
        self.diverge_on_both()
        self.add_review_fixes(*entries)
        plan = run(self.primary, "rev-parse", "plan/x")
        root = Path(self.temp.name).resolve() / "merger"
        run(self.primary, "worktree", "add", "-b", "claude/merger", str(root), "plan/x")
        self.start_merge(root)
        for name in ("src.txt", "other.txt"):
            (root / name).write_text("resolved\n")
        run(root, "add", "-A")
        run(root, "commit", "-m", subject)
        return root, plan

    def test_sync_keeps_only_a_qualifying_r_merge(self):
        entries = [("src.txt", "main-conflict"), ("other.txt", "main-conflict")]
        root, plan = self.merged_session("x R1: resolve conflicts with main", entries)
        self.assertIn("R merge with main kept", git_land.sync(root, "plan/x"))
        for subject in ("x T1: resolve conflicts with main", "x R9: resolve conflicts with main"):
            with self.subTest(subject=subject):
                self.tearDown()
                self.setUp()
                root, plan = self.merged_session(subject, entries)
                with self.assertRaises(git_land.Blocked):
                    git_land.land(root, "plan/x")
                self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def test_an_unrelated_second_parent_is_not_kept(self):
        entries = [("src.txt", "main-conflict"), ("other.txt", "main-conflict")]
        self.diverge_on_both()
        self.add_review_fixes(*entries)
        plan = run(self.primary, "rev-parse", "plan/x")
        run(self.primary, "branch", "unrelated", "main~3")
        self.commit_on("unrelated", "u.txt", "u\n")
        root = Path(self.temp.name).resolve() / "merger"
        run(self.primary, "worktree", "add", "-b", "claude/merger", str(root), "plan/x")
        run(root, "merge", "--no-ff", "-m", "x R1: resolve conflicts with main", "unrelated")
        self.start_merge(root)
        for name in ("src.txt", "other.txt"):
            (root / name).write_text("resolved\n")
        run(root, "add", "-A")
        run(root, "commit", "-m", "x R2: resolve conflicts with main")
        with self.assertRaises(git_land.Blocked):
            git_land.land(root, "plan/x")
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)

    def commit_on(self, branch, name, text):
        holder = Path(self.temp.name).resolve() / f"on-{branch}"
        run(self.primary, "worktree", "add", str(holder), branch)
        self.commit(holder, name, text, f"docs: {name}")
        run(self.primary, "worktree", "remove", "--force", str(holder))

    def test_main_gaining_a_commit_leaves_a_fresh_session_out(self):
        git_land.sync(self.session, "plan/x")
        self.commit(self.session, "src.txt", "task\n", "x T1: task")
        git_land.land(self.session, "plan/x")
        self.commit(self.primary, "specification/fix.md", "fix\n", "docs: fix on main only")
        fresh = Path(self.temp.name).resolve() / "fresh"
        run(self.primary, "worktree", "add", "-b", "claude/fresh", str(fresh), "main")
        report = git_land.sync(fresh, "plan/x")
        self.assertNotIn("already contains", report)
        self.assertEqual(run(fresh, "rev-parse", "HEAD"), run(self.primary, "rev-parse", "plan/x"))

    def test_main_commits_on_the_chain_stop_the_fast_path(self):
        entries = [("src.txt", "main-conflict"), ("other.txt", "main-conflict")]
        self.add_review_fixes(*entries)
        run(self.primary, "merge", "--ff-only", "plan/x")  # main now contains the plan tip
        self.commit(self.primary, "specification/m2.md", "m2\n", "docs: m2")
        root = Path(self.temp.name).resolve() / "merger"
        run(self.primary, "worktree", "add", "-b", "claude/merger", str(root), "main")
        self.commit(self.primary, "specification/m3.md", "m3\n", "docs: m3")
        run(root, "merge", "--no-ff", "-m", "x R1: resolve conflicts with main", "main")
        self.assertTrue(git_land.pr_lane(root))
        self.assertFalse(git_land.r_merge_kept(root, "plan/x"))
        self.assertNotIn("already contains", git_land.sync(root, "plan/x"))

    def test_private_lane_never_keeps_the_merge(self):
        entries = [("src.txt", "main-conflict"), ("other.txt", "main-conflict")]
        self.diverge_on_both()
        self.add_review_fixes(*entries)
        plan = run(self.primary, "rev-parse", "plan/x")
        run(self.primary, "rm", "-q", "--", ".github/pr-evidence.json")
        run(self.primary, "commit", "-m", "docs: leave the pull-request lane")
        root = Path(self.temp.name).resolve() / "merger"
        run(self.primary, "worktree", "add", "-b", "claude/merger", str(root), "plan/x")
        self.start_merge(root)
        for name in ("src.txt", "other.txt"):
            (root / name).write_text("resolved\n")
        run(root, "add", "-A")
        run(root, "commit", "-m", "x R1: resolve conflicts with main")
        self.assertFalse(git_land.pr_lane(root))
        with self.assertRaises(git_land.Blocked):
            git_land.land(root, "plan/x")
        self.assertEqual(run(self.primary, "rev-parse", "plan/x"), plan)


if __name__ == "__main__":
    unittest.main()
