#!/usr/bin/env python3
"""Worktree-safe branch handling for lifecycle agents.

Git lets a branch be checked out in only one worktree. Agents therefore never
check out the shared branches (`main`, `plan/<slug>`). Each session commits on
its own session branch and lands the commits on the shared branch by fast-forward,
wherever that branch is checked out.

  sync TARGET [--create]
                   rebase this session branch onto TARGET (start of session);
                   --create makes a missing plan/<slug> from main first. For
                   plan/<slug>, commits the session shares with main but the plan
                   branch lacks are left out (git rebase --onto), so a session
                   created from main never carries them onto the plan branch
  land TARGET [--final] [--no-cleanup]
                   sync, then fast-forward TARGET to HEAD; --final also marks this
                   linked worktree finished for tidy (the session's last land). An
                   approved land on main records the plans it integrated and then
                   removes their finished leftovers, unless --no-cleanup is given
  status           show which worktree holds each shared branch
  release          detach HEAD if this worktree holds a shared branch
  sync, land and release accept --worktree SPEC (a path, folder name or branch) to act
                   on that worktree from any checkout of the repository
  tidy [--apply] [--min-idle HOURS] [--include-harness]
                   list finished worktrees and merged session branches, saving the
                   list; --apply removes only items from that list that are unchanged.
                   A worktree is finished when it is merged, clean and either marked
                   by a final land or idle for HOURS (default 48); a workflow-owned
                   worktree whose attributed plans are all archived and integrated
                   finishes after one idle hour. Locked worktrees, the calling
                   worktree and shared branches are kept. Worktrees that an app owns
                   are only reported unless --include-harness is given. Archived,
                   integrated plan/<slug> branches with no dependants are deleted;
                   removals are appended to agent-workflow-tidy.log.

A linked worktree with a detached HEAD (as Codex creates them) gets a session
branch at HEAD automatically; the primary checkout never does.

A recognised OS write denial in a mutating Git step prints `GIT WRITE DENIED:` (exit 1)
with the Git command, worktree and original output; every other failure prints `BLOCKED:`.

Landing on `main` is limited to specification-only commits unless
`--maintainer-approved` is given (plan integration needs maintainer approval).
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import errno
import fcntl
import fnmatch
from functools import wraps
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time


class Blocked(Exception):
    """A refusal, printed as BLOCKED:, optionally with a (actor, text) remedy printed as REMEDY:.

    Remedy text may hold the literal placeholders <cmd>, <root>, <wcmd>, <qroot>, <primary> and
    <qprimary> (the shell-quoted primary checkout), which main() fills in.
    """

    def __init__(self, message: str = "", *, remedy: tuple[str, str] | None = None):
        super().__init__(message)
        self.remedy = remedy


class GitWriteDenied(Blocked):
    """A mutating Git step failed with a recognised OS write denial (printed as GIT WRITE DENIED:).

    The label describes the shape of the diagnostic only. It grants no authority to
    retry, bypass a hook or widen permissions; agent guidance decides whether replay is safe.
    """


_REASON = r"(?:Operation not permitted|Permission denied|Read-only file system)"
_DENIAL = re.compile(
    r"(?:fatal|error): (?:"
    r"(?:(?:update_ref failed for ref '[^']+': )?cannot lock ref '[^']+': )?Unable to create '[^']+\.lock': "
    r"|could not create temporary .+: "
    r"|unable to create file .+: "
    rf")(?:{_REASON})"
)
_MISSING_DIR = re.compile(
    r"(?:fatal|error): (?:update_ref failed for ref '[^']+': )?"
    r"cannot lock ref '[^']+': unable to create directory for (?P<path>.+)"
)
_PROBE_DENIALS = (errno.EPERM, errno.EACCES, errno.EROFS)
_UPDATING = re.compile(r"Updating [0-9a-f]+\.\.[0-9a-f]+")
_C_LOCALE = {**os.environ, "LC_ALL": "C"}
_REBASE_MARKERS = ("rebase-merge", "rebase-apply")
_COMPETING_STATE = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "sequencer")
DONE_MARKER = "agent-workflow-done"  # in a linked worktree's own Git directory
TIDY_PLAN = "agent-workflow-tidy.json"  # in the common Git directory
DONE_GRACE = 3600  # seconds a final land waits before tidy may remove the worktree
PLAN_MAX_AGE = 24 * 3600
PLANS_MARKER = "agent-workflow-plans"  # in a linked worktree's own Git directory
TIDY_LOG = "agent-workflow-tidy.log"  # removal log in the common Git directory
INTEGRATIONS = "agent-workflow-integrations.log"  # integration record in the common Git directory
REGENERABLE = (
    "node_modules/",
    ".cache/",
    "coverage/",
    "dist/",
    "out/",
    "zig-cache/",
    ".zig-cache/",
    "zig-out/",
    "__pycache__/",
    ".pytest_cache/",
    ".ruff_cache/",
    "test-results/",
    "playwright-report/",
    "blob-report/",
    ".agent-workflow/",
    ".eslintcache",
    ".DS_Store",
    "*.tsbuildinfo",
    "*.pyc",
)
SLUG = r"[a-z0-9][a-z0-9-]*"
_SLUG = re.compile(SLUG)
_SUBJECT = re.compile(rf"^(?P<slug>{SLUG}) (?:T[1-9]\d*|R[1-9]\d*|plan|review|closure|amend): \S")
_PROVENANCE_ROOT = "specification/plans/fix-authorisations/"
_SUBJECT_EVIDENCE_SUFFIXES = (".subject-exception", ".subject-exception-attestation")
_ORIGINAL_GRAPH = ContextVar("original_graph", default=None)


@contextmanager
def scoped_environment(values):
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def git_environment(env):
    if env is None or _ORIGINAL_GRAPH.get() is None:
        return env
    return {**env, "GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": ""}


def reject_grafts(path: Path):
    try:
        with path.open("rb") as stream:
            if any(line.strip() and not line.startswith(b"#") for line in stream):
                raise Blocked(f"Cannot prove original Git history with grafts: {path}")
    except FileNotFoundError:
        pass


def original_graph(operation):
    @wraps(operation)
    def run(root, *args, **kwargs):
        if _ORIGINAL_GRAPH.get() is not None:
            return operation(root, *args, **kwargs)
        configured = os.environ.get("GIT_GRAFT_FILE")
        if configured is None:
            graft_file = Path(
                git(
                    root, "rev-parse", "--path-format=absolute", "--git-path", "info/grafts"
                ).stdout.rstrip("\n")
            )
            reject_grafts(graft_file)
        elif configured:
            reject_grafts(root.absolute() / configured)
        # An empty override disables the graft file and avoids Git's warning
        # for an existing empty file such as /dev/null.
        with scoped_environment({"GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": ""}):
            if git(root, "rev-parse", "--is-shallow-repository").stdout.strip() == "true":
                raise Blocked("Cannot prove original Git history in a shallow repository")
            relative = (
                Path(configured) if configured and not Path(configured).is_absolute() else None
            )
            token = _ORIGINAL_GRAPH.set((root.absolute(), relative))
            try:
                return operation(root, *args, **kwargs)
            finally:
                _ORIGINAL_GRAPH.reset(token)

    return run


def reject_worktree_grafts(root: Path):
    graph = _ORIGINAL_GRAPH.get()
    if graph is not None:
        origin, relative_graft = graph
        if relative_graft is not None and root.absolute() != origin:
            # Git applies a relative override after -C, including in a target holder.
            reject_grafts(root.absolute() / relative_graft)


def git(
    root: Path, *args: str, check: bool = True, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    reject_worktree_grafts(root)
    result = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, env=git_environment(env)
    )
    if check and result.returncode:
        raise Blocked(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result


def is_write_denial(result: subprocess.CompletedProcess, merge: bool = False) -> bool:
    """True only for exactly one recognised stderr line and no other output (bar merge's Updating line)."""
    err = [line for line in result.stderr.splitlines() if line.strip()]
    out = [line for line in result.stdout.splitlines() if line.strip()]
    if len(err) != 1 or not _DENIAL.fullmatch(err[0]):
        return False
    return not out or (merge and len(out) == 1 and bool(_UPDATING.fullmatch(out[0])))


def failure_text(
    root: Path, args: tuple[str, ...], result: subprocess.CompletedProcess, note: str = ""
) -> str:
    err, out = result.stderr.strip(), result.stdout.strip()
    lines = [f"git {' '.join(args)}", f"worktree: {root}"]
    if note:
        lines.append(note)
    lines.append(err or out)
    if err and out:
        lines.append(f"stdout:\n{out}")
    return "\n".join(lines)


def _probe_line(target: Path, exc: OSError) -> str:
    return f"write probe: mkdir {target}: {os.strerror(exc.errno) if exc.errno else exc}"


def probe_missing_ref_dir(
    root: Path, args: tuple[str, ...], result: subprocess.CompletedProcess, path: str, note: str
) -> Blocked:
    """Repeat Git's failed leading-directory step once to learn whether the OS denies the write.

    Git reports `unable to create directory for <path>` without errno, so the label rests on
    an observed mkdir error. Only the three ref-update steps reach this probe. It never creates
    a ref or lock file and removes any directory it creates.
    """
    detail = failure_text(root, args, result, note)
    try:
        common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    except Blocked as exc:
        return Blocked(f"{detail}\nwrite probe: common Git directory could not be resolved: {exc}")
    if not common:
        return Blocked(f"{detail}\nwrite probe: common Git directory could not be resolved")
    canonical = os.path.realpath(common)
    prefix = next(
        (p for p in (f"{common}/refs/", f"{canonical}/refs/") if path.startswith(p)), None
    )
    parts = path[len(prefix) :].split("/") if prefix and os.path.isabs(path) else []
    if not parts or any(part in ("", ".", "..") for part in parts):
        return Blocked(
            f"{detail}\nwrite probe: not run; {path} is not a plain path under {canonical}/refs/"
        )
    current = Path(canonical) / "refs"
    target = None
    for part in [None, *parts[:-1]]:
        if part is not None:
            current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            if part is None:
                return Blocked(f"{detail}\nwrite probe: not run; {current} does not exist")
            target = current
            break
        except OSError as exc:
            return Blocked(f"{detail}\nwrite probe: not run; cannot inspect {current}: {exc}")
        if not stat.S_ISDIR(mode):
            return Blocked(
                f"{detail}\nwrite probe: not run; {current} is not a real directory (symlink or file)"
            )
    if target is None:
        return Blocked(f"{detail}\nwrite probe: not run; the parent directory of {path} now exists")
    try:
        os.mkdir(target)
    except OSError as exc:
        line = _probe_line(target, exc)
        if exc.errno in _PROBE_DENIALS:
            return GitWriteDenied(f"{detail}\n{line}")
        return Blocked(f"{detail}\n{line}")
    try:
        os.rmdir(target)
    except OSError as exc:
        return Blocked(
            f"{detail}\nwrite probe: created {target} but could not remove it ({exc}); "
            "an empty directory is left for the operator to inspect and remove"
        )
    return Blocked(
        f"{detail}\nwrite probe: created and removed {target}; not a write denial at probe time"
    )


def git_mutate(
    root: Path,
    *args: str,
    check: bool = True,
    merge: bool = False,
    classify: bool = True,
    note: str = "",
    probe: bool = False,
) -> subprocess.CompletedProcess:
    """Run a mutating Git step in the C locale, raising GitWriteDenied for a recognised write denial.

    PROBE marks the three ref-update steps, which may also meet the missing-directory shape.
    """
    result = git(root, *args, check=False, env=_C_LOCALE)
    if result.returncode:
        if classify and is_write_denial(result, merge):
            raise GitWriteDenied(failure_text(root, args, result, note))
        if classify and probe:
            err = [line for line in result.stderr.splitlines() if line.strip()]
            out = [line for line in result.stdout.splitlines() if line.strip()]
            found = _MISSING_DIR.fullmatch(err[0]) if len(err) == 1 and not out else None
            if found:
                raise probe_missing_ref_dir(root, args, result, found.group("path"), note)
        if check:
            raise Blocked(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result


def marker_path(root: Path, name: str) -> Path:
    return Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", name).stdout.strip())


def marker_present(root: Path, name: str) -> bool:
    """Checked existence probe: a missing path is False, any other error is a Blocked probe failure."""
    path = marker_path(root, name)
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise Blocked(f"Cannot inspect {path}: {exc}") from exc
    return True


def _hard_stop(detail: str, root: Path, reason: str) -> Blocked:
    return Blocked(
        f"{detail}\n{reason}\nOperator inspection required in {root}: check `git status` and the rebase state, "
        "then resolve it by hand. The wrapper does not clear any other Git state.",
        remedy=(
            "operator",
            "inspect `git -C <root> status` and resolve the rebase state by hand; "
            "the wrapper does not clear it. Then run `<cmd>` in <root>.",
        ),
    )


def rebase_failure(
    root: Path,
    branch: str,
    target: str,
    original: str,
    onto: str,
    result: subprocess.CompletedProcess,
    args: tuple[str, ...] | None = None,
) -> Blocked:
    """Build the error for a failed rebase, cleaning up only a rebase this call demonstrably started."""
    detail = failure_text(root, args or ("rebase", target), result)
    denied = is_write_denial(result)
    try:
        present = [m for m in _REBASE_MARKERS if marker_present(root, m)]
        if not present:
            report = "No rebase markers remain; git rebase --abort skipped."
            if denied:
                return GitWriteDenied(f"{detail}\n{report}")
            return Blocked(
                f"Rebase of {branch} onto {target} failed; no rebase markers remain:\n{detail}"
            )
        if len(present) != 1:
            return _hard_stop(
                detail,
                root,
                f"Both rebase marker directories exist ({', '.join(present)}); abort not attempted.",
            )
        expected = {"head-name": f"refs/heads/{branch}", "orig-head": original, "onto": onto}
        base = marker_path(root, present[0])
        try:
            found = {name: (base / name).read_text().strip() for name in expected}
        except OSError as exc:
            return _hard_stop(
                detail,
                root,
                f"Rebase metadata in {base} is unreadable ({exc}); abort not attempted.",
            )
        if found != expected:
            return _hard_stop(
                detail,
                root,
                f"Rebase metadata in {base} does not match this rebase; abort not attempted.",
            )
        competing = [c for c in _COMPETING_STATE if marker_present(root, c)]
        if competing:
            return _hard_stop(
                detail,
                root,
                f"Another operation is in progress ({', '.join(competing)}); abort not attempted.",
            )
        abort = git(root, "rebase", "--abort", check=False, env=_C_LOCALE)
        abort_report = failure_text(root, ("rebase", "--abort"), abort).replace("\n", "\n  ")
        abort_report = f"Abort exit status {abort.returncode}:\n  {abort_report}"
        remaining = [m for m in _REBASE_MARKERS if marker_present(root, m)]
    except Blocked as exc:
        return _hard_stop(detail, root, f"Rebase cleanup could not be verified: {exc}")
    if abort.returncode or remaining:
        why = (
            "git rebase --abort failed"
            if abort.returncode
            else f"git rebase --abort exited 0 but {', '.join(remaining)} remains"
        )
        return _hard_stop(detail, root, f"{why}.\n{abort_report}")
    if denied:
        return GitWriteDenied(
            f"{detail}\nRebase aborted successfully; no rebase markers remain.\n{abort_report}"
        )
    return Blocked(
        f"Rebase of {branch} onto {target} conflicted and was aborted:\n{detail}\n{abort_report}"
    )


def repo_root(start: Path) -> Path:
    return Path(git(start, "rev-parse", "--show-toplevel").stdout.strip())


def is_shared(branch: str) -> bool:
    return branch == "main" or branch.startswith("plan/")


def current_branch(root: Path) -> str | None:
    result = git(root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    return result.stdout.strip() or None


def holders(root: Path) -> dict[str, Path]:
    """Map branch name -> worktree path for every checked-out branch."""
    found: dict[str, Path] = {}
    path = None
    for line in git(root, "worktree", "list", "--porcelain").stdout.splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :])
        elif line.startswith("branch refs/heads/") and path is not None:
            found[line[len("branch refs/heads/") :]] = path
    return found


def resolve_worktree(start: Path, spec: str) -> Path:
    """Resolve a --worktree value to the path of exactly one live worktree of this repository.

    SPEC is tried as a branch (short or refs/heads/...), a path (absolute, or relative to the
    invoking checkout's root) and a worktree folder name; the matches are combined by path.
    """
    if not spec.strip():
        raise Blocked("--worktree needs a path, folder name or branch")
    start_root = repo_root(start)
    entries = [e for e in _worktree_records(start_root) if "bare" not in e]
    ref = spec if spec.startswith("refs/heads/") else f"refs/heads/{spec}"
    try:
        given = Path(spec).expanduser()
        if not given.is_absolute():
            given = start_root / given
        wanted: Path | None = given.resolve(strict=False)
    except (RuntimeError, OSError):
        wanted = None  # unknown ~user: the other matchers still apply
    matched: dict[Path, dict[str, str]] = {}
    for entry in entries:
        path = Path(entry["worktree"]).resolve(strict=False)
        if (
            entry.get("branch") == ref
            or (wanted is not None and path == wanted)
            or Path(entry["worktree"]).name == spec
        ):
            matched.setdefault(path, entry)

    def missing(path: Path, entry: dict[str, str]) -> bool:
        return "prunable" in entry or not path.is_dir()

    live = {p: e for p, e in matched.items() if not missing(p, e)}
    if len(live) == 1:
        return next(iter(live))
    if live:
        listing = ", ".join(
            f"{p} ({e.get('branch', '').removeprefix('refs/heads/') or 'detached'})"
            for p, e in live.items()
        )
        raise Blocked(f"'{spec}' matches several worktrees: {listing}; pass the absolute path")
    if matched:
        raise Blocked(
            f"Worktree {', '.join(str(p) for p in matched)} is missing on disk; "
            "run git worktree prune or pass another worktree"
        )
    raise Blocked(
        f"No worktree of this repository matches '{spec}'; run bun run git:status to list them"
    )


def require_branch(root: Path, name: str) -> str:
    result = git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}", check=False)
    if result.returncode:
        raise Blocked(f"Branch {name} does not exist")
    return result.stdout.strip()


def require_clean(root: Path, *, own: bool = False) -> None:
    """Refuse a rebase in progress or uncommitted tracked changes.

    OWN is true only for the session root in sync and land: the refusal then lists the paths and
    carries an agent remedy. Holder and other calls keep the plain message and no remedy.
    """
    for marker in (*_REBASE_MARKERS, "MERGE_HEAD"):
        if marker_present(root, marker):
            raise Blocked("A rebase or merge is in progress; finish or abort it first")
    status = git(root, "status", "--porcelain", "--untracked-files=no").stdout
    if status.strip():
        message = "Tracked changes are uncommitted; commit your own paths first"
        if not own:
            raise Blocked(message)
        paths = [line[3:] for line in status.splitlines() if line.strip()]
        shown = ", ".join(paths[:10])
        more = f" (+{len(paths) - 10} more)" if len(paths) > 10 else ""
        raise Blocked(
            f"{message}\nuncommitted in {root}: {len(paths)} path(s): {shown}{more}",
            remedy=(
                "agent",
                "if every path listed is one this session created, changed or deleted, commit "
                "them under the normal rules (for plan-task paths run `bun run plans:task <plan> "
                "--check-scope --task <ID>` and `--complete` first; stage explicit paths only; use "
                "the repository commit subject), then rerun `<cmd>` once in <root>. If any path "
                "is not the session's own or more than 10 are listed, stop and report them.",
            ),
        )


PR_EVIDENCE = ".github/pr-evidence.json"
_PR_MESSAGE = (
    "main changes only through pull requests in this repository (.github/pr-evidence.json on main)"
)
_PR_REMEDY = (
    "operator",
    "push <branch> at <head sha> and open a pull request against main; merge it with PR-Evidence "
    "(docs/WORKFLOW.md § Pull requests and merge evidence); after it merges, update local main, "
    "because git:sync main rebases onto it, with "
    "`git -C <qprimary> pull --ff-only origin main`",
)


def pr_lane(root: Path) -> bool:
    """True when the tree of the local main branch holds .github/pr-evidence.json.

    Reads only local Git objects. A missing main branch or file is the private lane; any other
    Git failure raises Blocked.
    """
    if git(root, "rev-parse", "--verify", "--quiet", "refs/heads/main", check=False).returncode:
        return False
    if git(root, "cat-file", "-e", f"refs/heads/main:{PR_EVIDENCE}", check=False).returncode == 0:
        return True
    listing = git(root, "ls-tree", "--name-only", "refs/heads/main", "--", PR_EVIDENCE)
    if listing.stdout.strip():
        raise Blocked(f"Cannot read {PR_EVIDENCE} on main")
    return False


def pr_refusal(branch: str, head: str) -> Blocked:
    """The refusal for any attempt to move main in the pull-request lane."""
    text = _PR_REMEDY[1].replace("<branch>", branch).replace("<head sha>", head)
    return Blocked(_PR_MESSAGE, remedy=(_PR_REMEDY[0], text))


def primary_checkout(root: Path) -> str:
    """The shell-quoted primary checkout, or the literal <primary checkout> when unknown."""
    try:
        return shlex.quote(_worktree_records(root)[0]["worktree"])
    except (Blocked, IndexError, KeyError, OSError):
        return "<primary checkout>"


def stale_main_note(root: Path) -> str | None:
    """A NOTE when origin/main exists locally and local main does not contain it."""
    if git(
        root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main", check=False
    ).returncode:
        return None
    if ancestor(root, "refs/remotes/origin/main", "refs/heads/main"):
        return None
    return (
        "NOTE: local main is behind origin/main; the maintainer updates it with "
        f"git -C {primary_checkout(root)} pull --ff-only origin main"
    )


def create_plan_branch(root: Path, target: str, base: str = "main") -> str:
    """Create plan/<slug> at BASE, but only for a plan that exists on BASE.

    In the pull-request lane the plan may be absent from BASE (it is authored on the branch).
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "verify-plan" / "scripts"))
    from plan_index import receipt_destination

    slug = target.removeprefix("plan/")
    if not target.startswith("plan/") or not slug or "/" in slug:
        raise Blocked(f"--create only makes plan/<slug> branches, not {target}")
    require_branch(root, base)
    plan = f"specification/plans/{slug}.md"
    lane = base == "main" and pr_lane(root)
    if (
        lane
        and not git(
            root, "cat-file", "-e", f"{base}:specification/plans/archive/{slug}.md", check=False
        ).returncode
    ):
        raise Blocked(
            f"{base} holds specification/plans/archive/{slug}.md; {slug} is already archived"
        )
    if not lane and git(root, "cat-file", "-e", f"{base}:{plan}", check=False).returncode:
        raise Blocked(f"Branch {target} does not exist and {base} has no {plan} to create it for")

    def read_blob(path: Path) -> str | None:
        entry = git(root, "ls-tree", base, "--", str(path), check=False)
        if entry.returncode:
            raise ValueError(f"Cannot inspect tree entry: {path}")
        if not entry.stdout:
            return None
        if not entry.stdout.startswith("100644 blob "):
            raise ValueError(f"Unsafe tree entry: {path}")
        result = subprocess.run(
            ["git", "-C", str(root), "show", f"{base}:{path}"], capture_output=True
        )
        return result.stdout.decode("utf-8") if not result.returncode else None

    try:
        text = read_blob(Path(plan))
        destination = receipt_destination(Path(plan), text or "", read_blob)
        if destination:
            raise Blocked(f"{plan} is an archive receipt; use {destination}")
    except ValueError as error:
        raise Blocked(str(error)) from error
    git_mutate(root, "branch", target, base, probe=True)
    return f"OK: created {target} at {base}"


@contextmanager
def git_operation_lock(root: Path):
    """Serialise cooperating wrapper mutations across the common Git directory."""
    common = Path(
        git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    )
    path = common / "agent-workflow-operation.lock"
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        stream = os.fdopen(descriptor, "r+b")
        fcntl.flock(stream, fcntl.LOCK_EX)
    except OSError as error:
        if error.errno in _PROBE_DENIALS:
            raise GitWriteDenied(f"Cannot acquire Git operation lock {path}: {error}") from error
        raise Blocked(f"Cannot acquire Git operation lock {path}: {error}") from error
    with stream:
        yield


def pinned_refs(root: Path, plan: str, plan_oid: str, main_oid: str) -> None:
    length = 64 if git(root, "rev-parse", "--show-object-format").stdout.strip() == "sha256" else 40
    if not all(
        re.fullmatch(rf"[0-9a-f]{{{length}}}", value or "") for value in (plan_oid, main_oid)
    ):
        raise Blocked("Both pins must be full object IDs")
    observed_plan = require_branch(root, plan)
    observed_main = require_branch(root, "main")
    if (observed_plan, observed_main) != (plan_oid, main_oid):
        raise Blocked(f"Pinned refs moved: {plan}={observed_plan}, main={observed_main}")


def pinned_session(root: Path) -> str:
    if is_primary(root):
        raise Blocked("Pinned operation requires a linked session worktree")
    branch = current_branch(root)
    if branch is None or is_shared(branch):
        raise Blocked("Pinned operation requires a named session branch")
    for marker in (*_REBASE_MARKERS, *_COMPETING_STATE):
        if marker_present(root, marker):
            raise Blocked(f"Git operation in progress: {marker}")
    require_clean(root)
    return git(root, "rev-parse", "HEAD").stdout.strip()


def plan_at(root: Path, revision: str, target: str, *, archived: bool = False):
    """Validate the canonical plan and index directly in a pinned Git tree."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "verify-plan" / "scripts"))
    import plan_index
    import plan_history
    import review_gate

    slug = target.removeprefix("plan/")
    if not target.startswith("plan/") or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise Blocked("Pinned operation requires plan/<slug>")
    active = Path("specification/plans") / f"{slug}.md"
    archive = active.parent / "archive" / active.name

    def blob(path: Path) -> str | None:
        entry = git(root, "ls-tree", "-z", revision, "--", str(path), check=False)
        if entry.returncode:
            raise ValueError(f"Cannot inspect tree entry: {path}")
        if not entry.stdout:
            return None
        if not entry.stdout.startswith("100644 blob "):
            raise ValueError(f"Unsafe tree entry: {path}")
        result = subprocess.run(
            ["git", "-C", str(root), "show", f"{revision}:{path}"], capture_output=True
        )
        return result.stdout.decode("utf-8") if not result.returncode else None

    try:
        direct, historical = blob(active), blob(archive)
        receipt = direct is not None and direct.startswith(plan_index.RECEIPT_MARKER)
        if receipt:
            direct = None
        if (direct is None) == (historical is None):
            raise ValueError(f"Missing or ambiguous canonical plan: {target}")
        path, text = (active, direct) if direct is not None else (archive, historical)
        normalized = text.replace("\r\n", "\n")
        history_path = None
        try:
            history_path = plan_history.sidecar_path(path, normalized)
            history_text = blob(history_path) if history_path is not None else None
            if history_path is not None and history_text is None:
                raise ValueError(f"Plan history sidecar is missing: {history_path}")
            combined, history = plan_history.combine(
                path,
                normalized,
                history_text.replace("\r\n", "\n") if history_text is not None else None,
            )
            errors = plan_history.sidecar_errors(path, normalized, history) if history_path else []
            if errors:
                raise ValueError("; ".join(errors))
            info = review_gate.metadata(combined)
            review_gate.check(combined, require_ready=info["status"] != "archived")
            if history_path is not None and info["status"] == "archived":
                records = review_gate.handoff_history(combined)
                if (
                    not records
                    or records[-1][1] != info["verifier"]
                    or records[-1][2]
                    not in {
                        "approved",
                        "migrated",
                    }
                ):
                    raise ValueError(
                        "No matching approved independent-review record in plan review history"
                    )
            if receipt:
                plan_index.receipt_destination(
                    active,
                    blob(active),
                    lambda candidate: combined if candidate == archive else blob(candidate),
                )
        except (ValueError, UnicodeError) as error:
            raise ValueError(f"{history_path or path}: {error}") from error
        if info["status"] not in (
            {"archived"} if archived else {"ready", "implemented", "archived"}
        ):
            raise ValueError(f"Ineligible plan status: {info['status']}")
        if (path == archive) != (info["status"] == "archived"):
            raise ValueError("Plan status and canonical location disagree")
        index = blob(active.parent / "README.md")
        if index is None:
            raise ValueError("Plan index is missing or unsafe")
        _, rows, _ = plan_index.parse(index)
        relative = path.relative_to(active.parent).as_posix()
        row = plan_index.require_row(rows, relative, info["status"])
        if row.fields[2:4] != [info["creator"], info["verifier"]]:
            raise ValueError("Plan index identity disagrees with the plan")
        return (
            path,
            text,
            tuple(row.fields),
            blob(active) if receipt else None,
            history_path,
            history_text,
        )
    except (ValueError, OSError, UnicodeError) as error:
        raise Blocked(str(error)) from error


def ref_transaction(
    root: Path, verify_ref: str, verify_oid: str, update_ref: str, old: str, new: str
) -> None:
    payload = f"start\nverify refs/heads/{verify_ref} {verify_oid}\nupdate refs/heads/{update_ref} {new} {old}\nprepare\ncommit\n"
    result = subprocess.run(
        ["git", "-C", str(root), "update-ref", "--stdin"],
        input=payload,
        capture_output=True,
        text=True,
        env=git_environment(_C_LOCALE),
    )
    if result.returncode:
        if is_write_denial(result):
            raise GitWriteDenied(failure_text(root, ("update-ref", "--stdin"), result))
        raise Blocked(
            f"Pinned ref transaction refused: {result.stderr.strip() or result.stdout.strip()}"
        )


def ancestor(root: Path, older: str, newer: str) -> bool:
    return git(root, "merge-base", "--is-ancestor", older, newer, check=False).returncode == 0


INDEX_PATH = "specification/plans/README.md"


def conflicted_paths(merged: subprocess.CompletedProcess) -> tuple[str, list[str]]:
    """The tree OID and conflicted paths from `git merge-tree --write-tree --name-only`."""
    lines = merged.stdout.split("\n")
    paths = []
    for line in lines[1:]:
        if not line:
            break
        paths.append(line)
    return lines[0], paths


def reconciled_tree(
    root: Path, merged: subprocess.CompletedProcess, plan_oid: str, main_oid: str, plan_path: Path
) -> str:
    """The merge tree for a conflict confined to the plan index, with that file reconciled.

    Raises Blocked, listing every conflicted path, when any other path conflicts.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "verify-plan" / "scripts"))
    import plan_index

    tree, paths = conflicted_paths(merged)
    if paths != [INDEX_PATH]:
        raise Blocked(
            f"Refresh merge conflicts in {', '.join(paths)}",
            remedy=(
                "decision",
                "record one main-conflict review fix per path in verify-implementation",
            ),
        )
    bases = git(root, "merge-base", "--all", plan_oid, main_oid).stdout.split()
    if len(bases) != 1:
        raise Blocked("Refresh needs a single merge base to reconcile the plan index")

    def index_at(revision: str) -> str:
        shown = git(root, "show", f"{revision}:{INDEX_PATH}", check=False)
        if shown.returncode:
            raise Blocked(f"Cannot read {INDEX_PATH} at {revision}")
        return shown.stdout

    try:
        text = plan_index.reconcile(
            index_at(main_oid), index_at(plan_oid), index_at(bases[0]), str(plan_path)
        )
    except ValueError as error:
        raise Blocked(f"Refresh cannot reconcile {INDEX_PATH}: {error}") from error
    with tempfile.TemporaryDirectory() as scratch:
        source = Path(scratch) / "README.md"
        source.write_text(text, encoding="utf-8")
        blob = git_mutate(root, "hash-object", "-w", str(source)).stdout.strip()
        env = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
        for args in (
            ("read-tree", tree),
            ("update-index", "--cacheinfo", f"100644,{blob},{INDEX_PATH}"),
        ):
            result = git(root, *args, check=False, env={**_C_LOCALE, **env})
            if result.returncode:
                raise Blocked(f"git {' '.join(args)}: {result.stderr.strip()}")
        written = git(root, "write-tree", check=False, env={**_C_LOCALE, **env})
        if written.returncode:
            if is_write_denial(written):
                raise GitWriteDenied(failure_text(root, ("write-tree",), written))
            raise Blocked(f"git write-tree: {written.stderr.strip()}")
    return written.stdout.strip()


@original_graph
def refresh_from_main(root: Path, target: str, approved: bool, plan_oid: str, main_oid: str) -> str:
    if not approved:
        raise Blocked("Refresh needs maintainer approval for this invocation")
    head = pinned_session(root)
    pinned_refs(root, target, plan_oid, main_oid)
    old_plan = plan_at(root, plan_oid, target)
    bootstrap = (
        target == "plan/plan-amendments-and-closure-links"
        and head == plan_oid
        and old_plan[0].parent.name == "archive"
    )
    if bootstrap:
        local_wrapper = root / "global-skills/implement/scripts/git_land.py"
        committed = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "show",
                f"{plan_oid}:global-skills/implement/scripts/git_land.py",
            ],
            capture_output=True,
        )
        if (
            local_wrapper.resolve() != local_wrapper
            or Path(__file__).resolve() != local_wrapper
            or committed.returncode
            or not local_wrapper.is_file()
            or local_wrapper.read_bytes() != committed.stdout
        ):
            raise Blocked("Bootstrap requires the pinned branch-local verified wrapper")
    if head != main_oid and not bootstrap:
        raise Blocked(
            "Refresh session HEAD must be pinned main (or the closed upgrade bootstrap tip)"
        )
    snapshot = git(root, "worktree", "list", "--porcelain", "-z").stdout
    held = holders(root)
    if target in held:
        raise Blocked(f"Plan branch is held in {held[target]}")
    main_holder = held.get("main")
    check_main_holder(root, main_holder, "primary" if main_holder else "unheld", main_oid, main_oid)
    if ancestor(root, main_oid, plan_oid):
        candidate = plan_oid
    elif ancestor(root, plan_oid, main_oid):
        candidate = main_oid
    else:
        lane = pr_lane(root)
        merged = git(
            root,
            "merge-tree",
            "--write-tree",
            *(("--name-only",) if lane else ()),
            plan_oid,
            main_oid,
            check=False,
            env=_C_LOCALE,
        )
        if lane and merged.returncode == 1 and merged.stdout.strip():
            tree = reconciled_tree(root, merged, plan_oid, main_oid, old_plan[0])
        elif merged.returncode:
            if is_write_denial(merged):
                raise GitWriteDenied(failure_text(root, ("merge-tree", "--write-tree"), merged))
            raise Blocked(
                f"Refresh merge is not clean: {merged.stderr.strip() or merged.stdout.strip()}"
            )
        else:
            tree = merged.stdout.splitlines()[0]
        candidate = git_mutate(
            root,
            "commit-tree",
            tree,
            "-p",
            plan_oid,
            "-p",
            main_oid,
            "-m",
            f"{target.removeprefix('plan/')} plan: refresh from main",
        ).stdout.strip()
    if plan_at(root, candidate, target) != old_plan:
        raise Blocked("Refresh would change the pinned plan, receipt or index row")
    if subject_evidence_tree(root, candidate, target) != subject_evidence_tree(
        root, plan_oid, target
    ):
        raise Blocked("Refresh would change the pinned subject exception evidence")
    if not ancestor(root, plan_oid, candidate) or not ancestor(root, main_oid, candidate):
        raise Blocked("Refresh candidate does not retain both pinned histories")
    pinned_refs(root, target, plan_oid, main_oid)
    if (
        git(root, "worktree", "list", "--porcelain", "-z").stdout != snapshot
        or target in holders(root)
        or pinned_session(root) != head
    ):
        raise Blocked("Worktree holders changed during refresh")
    check_main_holder(root, main_holder, "primary" if main_holder else "unheld", main_oid, main_oid)
    if candidate == plan_oid:
        return f"NOOP: {target} already contains pinned main"
    ref_transaction(root, "main", main_oid, target, plan_oid, candidate)
    return f"OK: refreshed {target} at {candidate}"


def check_main_holder(root: Path, holder: Path | None, mode: str, old: str, new: str) -> None:
    if mode == "unheld":
        if holder is not None:
            raise Blocked(f"Expected unheld main; held in {holder}")
        return
    if mode != "primary" or holder is None or not is_primary(holder):
        raise Blocked("Expected main to be held by the primary worktree")
    if current_branch(holder) != "main" or git(holder, "rev-parse", "HEAD").stdout.strip() != old:
        raise Blocked("Primary main holder changed")
    for marker in (*_REBASE_MARKERS, *_COMPETING_STATE):
        if marker_present(holder, marker):
            raise Blocked(f"Git operation in progress in primary holder: {marker}")
    require_clean(holder)
    changed = git(root, "diff", "--name-only", "-z", old, new).stdout.split("\0")
    untracked = git(holder, "ls-files", "--others", "-z").stdout.split("\0")
    for source in filter(None, untracked):
        for destination in filter(None, changed):
            if (
                source == destination
                or source.startswith(destination + "/")
                or destination.startswith(source + "/")
            ):
                raise Blocked(f"Untracked path collides with publication: {source}")


@original_graph
def publish_plan(
    root: Path,
    target: str,
    approved: bool,
    plan: str,
    plan_oid: str,
    main_oid: str,
    holder_mode: str,
) -> str:
    if target == "main" and pr_lane(root):
        raise pr_refusal(plan, plan_oid)
    if target != "main" or not approved:
        raise Blocked("Pinned publication requires main and maintainer approval")
    head = pinned_session(root)
    pinned_refs(root, plan, plan_oid, main_oid)
    if head != plan_oid:
        raise Blocked("Publication session HEAD must equal pinned plan")
    plan_at(root, plan_oid, plan, archived=True)
    if not ancestor(root, main_oid, plan_oid):
        raise Blocked("Pinned main is not an ancestor of pinned plan")
    snapshot = git(root, "worktree", "list", "--porcelain", "-z").stdout
    holder = holders(root).get("main")
    check_main_holder(root, holder, holder_mode, main_oid, plan_oid)
    pinned_refs(root, plan, plan_oid, main_oid)
    if (
        git(root, "worktree", "list", "--porcelain", "-z").stdout != snapshot
        or pinned_session(root) != head
    ):
        raise Blocked("Worktree holders or session changed during publication")
    check_main_holder(root, holder, holder_mode, main_oid, plan_oid)
    if holder is None:
        ref_transaction(root, plan, plan_oid, "main", main_oid, plan_oid)
    else:
        result = git_mutate(
            holder,
            "merge",
            "--ff-only",
            "--no-overwrite-ignore",
            plan_oid,
            check=False,
            merge=True,
            note=f"primary holder: {holder}",
        )
        if result.returncode:
            raise Blocked(
                f"Primary fast-forward failed: {result.stderr.strip() or result.stdout.strip()}"
            )
    if require_branch(root, "main") != plan_oid or require_branch(root, plan) != plan_oid:
        raise Blocked("Publication produced inconsistent refs; inspect the observed state")
    if holder is not None:
        if (
            current_branch(holder) != "main"
            or git(holder, "rev-parse", "HEAD").stdout.strip() != plan_oid
        ):
            raise Blocked("Primary holder has an inconsistent HEAD after publication")
        require_clean(holder)
    plan_at(root, plan_oid, plan, archived=True)
    return f"OK: published {plan} to main at {plan_oid}"


def new_session_branch(root: Path) -> str:
    """Name for a detached linked worktree: session/<worktree>, or session/<id> for <id>/<repo> layouts."""
    common = Path(
        git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    ).resolve()
    name = root.name if root.name != common.parent.name else root.parent.name
    name = "".join(c if c.isalnum() or c in "-_." else "-" for c in name).strip("-.") or "worktree"
    candidate, n = f"session/{name}", 2
    while (
        git(
            root, "rev-parse", "--verify", "--quiet", f"refs/heads/{candidate}", check=False
        ).returncode
        == 0
    ):
        candidate, n = f"session/{name}-{n}", n + 1
    return candidate


def ensure_branch(root: Path) -> str | None:
    """Return a message after giving a detached linked worktree its own session branch."""
    if current_branch(root) is not None:
        return None
    if is_primary(root):
        raise Blocked("HEAD is detached in the primary checkout; switch it back to main")
    branch = new_session_branch(root)
    git_mutate(root, "switch", "-c", branch, probe=True)
    return f"OK: HEAD was detached; created session branch {branch}"


def session_branch(root: Path, target: str) -> str | None:
    """Return the session branch, or None when already on TARGET."""
    branch = current_branch(root)
    if branch is None:
        raise Blocked(
            "HEAD is detached; create a session branch first (git switch -c <session-branch>)"
        )
    if branch == target:
        return None
    if is_shared(branch):
        raise Blocked(f"On shared branch {branch}; land {target} from a session branch instead")
    return branch


def plan_slug(target: str) -> str | None:
    """The slug of a plan/<slug> target, or None."""
    slug = target.removeprefix("plan/")
    return slug if target.startswith("plan/") and _SLUG.fullmatch(slug) else None


def subject_slugs(subjects: list[str]) -> set[str]:
    """Slugs of the commit subjects that follow the plan grammar."""
    return {m.group("slug") for m in map(_SUBJECT.match, subjects) if m}


def reflog_slugs(root: Path) -> set[str]:
    """Slugs of plan commits made in this worktree, from its own HEAD reflog."""
    result = git(root, "reflog", "show", "--format=%gs", "HEAD", check=False)
    if result.returncode:
        return set()
    messages = [
        line.partition(": ")[2] for line in result.stdout.splitlines() if line.startswith("commit")
    ]
    return subject_slugs(messages)


def plan_attribution(root: Path) -> set[str]:
    """Plans a linked worktree worked on: its attribution file, else its own commit reflog."""
    try:
        gitdir = Path(git(root, "rev-parse", "--absolute-git-dir").stdout.strip())
        text = (gitdir / PLANS_MARKER).read_text(encoding="utf-8")
    except FileNotFoundError:
        return reflog_slugs(root)
    except (OSError, UnicodeError, Blocked):
        return set()
    return {line for line in text.splitlines() if _SLUG.fullmatch(line)}


def record_plans(root: Path, slugs) -> str | None:
    """Add SLUGS to this linked worktree's attribution file; a NOTE on failure, never a block."""
    slugs = {s for s in slugs if _SLUG.fullmatch(s)}
    if not slugs or is_primary(root):
        return None
    path = None
    try:
        gitdir = Path(git(root, "rev-parse", "--absolute-git-dir").stdout.strip())
        path = gitdir / PLANS_MARKER
        merged = sorted(plan_attribution(root) | slugs)
        temporary = gitdir / f"{PLANS_MARKER}.tmp"
        try:
            temporary.write_text("".join(f"{s}\n" for s in merged), encoding="utf-8")
            os.replace(temporary, path)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise
    except (OSError, Blocked) as exc:
        return (
            f"NOTE: could not record plan attribution in {path or PLANS_MARKER} ({exc}); "
            "tidy will fall back to commit history"
        )
    return None


def _join(messages: list[str | None]) -> str:
    return "\n".join(m for m in messages if m)


@original_graph
def sync_command(root: Path, target: str, create: bool = False) -> str:
    """`sync` as the command line runs it: the sync, then plan attribution for plan/<slug>."""
    messages = [sync(root, target, create)]
    slug = plan_slug(target)
    if slug:
        messages.append(record_plans(root, {slug}))
    return _join(messages)


def main_only_commits(root: Path, target: str) -> list[str]:
    """Commits HEAD shares with main that the plan/<slug> TARGET lacks; empty for other targets.

    A session created from main while main is ahead of the plan branch carries such commits. A
    plain rebase would replay them onto the plan branch, and a land would then publish them there.
    """
    if (
        plan_slug(target) is None
        or git(root, "rev-parse", "--verify", "--quiet", "refs/heads/main", check=False).returncode
    ):
        return []
    ref = f"refs/heads/{target}"
    session = git(root, "rev-list", "HEAD", "--not", ref).stdout.split()
    if not session:
        return []
    main = set(git(root, "rev-list", "refs/heads/main", "--not", ref).stdout.split())
    return [commit for commit in session if commit in main]


def describe_commits(root: Path, commits: list[str], limit: int = 10) -> str:
    """Indented `<short> <subject>` lines for COMMITS, at most LIMIT of them."""
    lines = git(root, "log", "--no-walk=unsorted", "--format=%h %s", *commits[:limit]).stdout
    shown = "\n".join(f"  {line}" for line in lines.splitlines())
    more = f"\n  (+{len(commits) - limit} more)" if len(commits) > limit else ""
    return f"{shown}{more}"


def own_upstream(root: Path, target: str, foreign: list[str], target_pin: str | None = None) -> str:
    """The upstream U for `git rebase --onto TARGET U` that replays only the session's own commits.

    U is the single merge base of HEAD and main. The replay set U..HEAD must equal the commits on
    neither main nor TARGET; any other topology is refused before Git state changes.
    """
    ref = target_pin or f"refs/heads/{target}"
    bases = git(root, "merge-base", "--all", "HEAD", "refs/heads/main").stdout.split()
    own = git(root, "rev-list", "HEAD", "--not", ref, "refs/heads/main").stdout.split()
    if len(bases) == 1:
        replay = git(root, "rev-list", "HEAD", "--not", bases[0]).stdout.split()
        if set(replay) == set(own):
            return bases[0]
    raise Blocked(
        f"HEAD carries {len(foreign)} commit(s) from main that {target} lacks, but its history "
        f"cannot be split into those and the session's own commits automatically; nothing was "
        f"changed. Commits from main that must stay off {target}:\n{describe_commits(root, foreign)}"
    )


def subject_evidence_in_history(root: Path, revision: str) -> bool:
    paths = git(
        root,
        "log",
        "--full-history",
        "--sparse",
        "-m",
        "--root",
        "--format=",
        "--name-only",
        "--no-renames",
        "-z",
        revision,
        "--",
        _PROVENANCE_ROOT,
    ).stdout.split("\0")
    return any(path.endswith(_SUBJECT_EVIDENCE_SUFFIXES) for path in paths)


def subject_evidence_tree(root: Path, revision: str, target: str) -> tuple[str, ...]:
    entries = git(
        root,
        "ls-tree",
        "-r",
        "-z",
        revision,
        "--",
        f"{_PROVENANCE_ROOT}{target.removeprefix('plan/')}/",
    ).stdout.split("\0")
    return tuple(entry for entry in entries if entry.endswith(_SUBJECT_EVIDENCE_SUFFIXES))


def r_merge_kept(root: Path, target: str) -> bool:
    """True when HEAD keeps reviewed `main-conflict` R merges that the plan branch TARGET lacks.

    A session that merged main to resolve conflicts carries main's commits, so a plain rebase
    would replay them onto the plan branch. The merge is kept only in the pull-request lane and
    only when every condition holds: the plan tip is an ancestor of HEAD; each two-parent commit
    on the first-parent chain above it merges a commit reachable from main and is a
    `{slug} R{n}:` commit for a main-conflict entry of the plan at HEAD; at least one such
    commit exists; no single-parent commit on the chain is one of main's own; no commit has
    more than two parents.
    """
    slug = plan_slug(target)
    if slug is None or not pr_lane(root):
        return False
    tip = git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{target}", check=False)
    if tip.returncode or not ancestor(root, tip.stdout.strip(), "HEAD"):
        return False
    chain = [
        line.split()
        for line in git(
            root, "rev-list", "--first-parent", "--parents", f"{tip.stdout.strip()}..HEAD"
        ).stdout.splitlines()
    ]
    merges = [entry for entry in chain if len(entry) == 3]
    if not merges or any(len(entry) > 3 for entry in chain):
        return False
    for commit, *parents in chain:
        if len(parents) == 1 and ancestor(root, commit, "refs/heads/main"):
            return False
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import task_gate

    text = None
    for path in (f"specification/plans/{slug}.md", f"specification/plans/archive/{slug}.md"):
        shown = git(root, "show", f"HEAD:{path}", check=False)
        if not shown.returncode:
            text = shown.stdout
            break
    if text is None:
        return False
    entries = task_gate.main_conflict_entries(text)
    for commit, _, second in merges:
        subject = git(root, "log", "-1", "--format=%s", commit).stdout.strip()
        if main_conflict_rid(slug, subject, entries) is None or not ancestor(
            root, second, "refs/heads/main"
        ):
            return False
    return True


def main_conflict_rid(slug: str, subject: str, entries) -> str | None:
    """The R ID of a `{slug} R{n}:` merge subject that names one of the main-conflict ENTRIES."""
    found = re.match(rf"^{re.escape(slug)} (R[1-9]\d*): \S", subject)
    return found.group(1) if found and found.group(1) in entries else None


@original_graph
def sync(root: Path, target: str, create: bool = False) -> str:
    messages = []
    creating = bool(
        create
        and git(
            root, "rev-parse", "--verify", "--quiet", f"refs/heads/{target}", check=False
        ).returncode
    )
    if creating:
        messages.append(create_plan_branch(root, target))
    pin = require_branch(root, target)
    messages += [m for m in [ensure_branch(root)] if m]
    branch = session_branch(root, target)
    foreign = main_only_commits(root, target) if branch is not None else []
    if branch is None:
        messages.append(f"OK: already on {target}")
    elif foreign and r_merge_kept(root, target):
        messages.append(f"OK: {branch} already contains {target} (R merge with main kept)")
    elif not foreign and ancestor(root, pin, "HEAD"):
        messages.append(f"OK: {branch} already contains {target}")
    else:
        require_clean(root, own=True)
        original = git(root, "rev-parse", "HEAD").stdout.strip()
        onto = require_branch(root, target)
        if subject_evidence_in_history(root, f"{onto}..{original}"):
            raise Blocked(
                f"Rebasing onto {target} would replay subject exception evidence. "
                "Keep this session branch and record fresh evidence in a new session at the target tip."
            )
        # A session may already share evidence with the target. Keep that common
        # history if an external writer changes the symbolic target after the proof.
        pinned_replay = subject_evidence_in_history(root, original)
        upstream = onto if pinned_replay else target
        args = ("rebase", upstream)
        if foreign:
            args = (
                "rebase",
                "--onto",
                upstream,
                own_upstream(root, target, foreign, onto if pinned_replay else None),
            )
        result = git(root, *args, check=False, env=_C_LOCALE)
        if result.returncode:
            raise rebase_failure(root, branch, target, original, onto, result, args)
        messages.append(f"OK: rebased {branch} onto {target}")
        if foreign:
            messages.append(
                f"OK: left out {len(foreign)} commit(s) that are on main but not on {target}; "
                f"they stay on main:\n{describe_commits(root, foreign)}"
            )
    if (
        not is_primary(root)
        and _owner(root.resolve(), _common_dir(root).parent, current_branch(root)) == "another tool"
    ):
        messages.append(
            "NOTE: git:tidy only reports this worktree, because it is outside .worktrees/, "
            "the Claude and Codex worktree folders and temporary directories; create session "
            "worktrees with git worktree add -b session/<name> .worktrees/<name> main"
        )
    if (target == "main" or creating) and pr_lane(root):
        messages.extend(m for m in [stale_main_note(root)] if m)
    return "\n".join(messages)


def mark_done(root: Path) -> str:
    """Record that this linked worktree's session has finished, for tidy."""
    if is_primary(root):
        return "OK: primary checkout is never tidied; no finish marker written"
    path = Path(git(root, "rev-parse", "--absolute-git-dir").stdout.strip()) / DONE_MARKER
    try:
        path.write_text(
            f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {current_branch(root) or 'detached'}\n"
        )
    except OSError as exc:
        return f"NOTE: could not write the finish marker {path} ({exc}); tidy will wait for the idle period instead"
    return "OK: marked this worktree finished; git:tidy may remove it after an hour without new commits"


@contextmanager
def pinned_format_checkout(root: Path, head: str):
    """Let the existing formatter read files and configuration from the pinned tree."""
    git_dir = git(root, "rev-parse", "--absolute-git-dir").stdout.strip()
    common = _common_dir(root)
    with tempfile.TemporaryDirectory(prefix="workflow-format-") as directory:
        temporary = Path(directory).resolve()
        checkout = temporary / "tree"
        checkout.mkdir()
        with scoped_environment(
            {
                "GIT_DIR": git_dir,
                "GIT_WORK_TREE": str(checkout),
                "GIT_INDEX_FILE": str(temporary / "index"),
            }
        ):
            git(checkout, "-c", "core.sparseCheckout=false", "read-tree", head)
            git(checkout, "checkout-index", "--all", f"--prefix={checkout}/")
            modules = checkout / "node_modules"
            if not os.path.lexists(modules):
                for installed in (root / "node_modules", common.parent / "node_modules"):
                    if installed.is_dir():
                        modules.symlink_to(installed, target_is_directory=True)
                        break
            yield checkout


def check_format_paths(root: Path, paths: list[str]) -> tuple[bool, str]:
    prettier = any(
        (root / name).is_file()
        for name in (
            ".prettierrc",
            ".prettierrc.json",
            ".prettierrc.js",
            ".prettierrc.cjs",
            ".prettierrc.mjs",
        )
    )
    package = root / "package.json"
    if not prettier and package.is_file():
        prettier = "prettier" in json.loads(package.read_text())
    dprint = any((root / name).is_file() for name in ("dprint.json", ".dprint.json"))
    ruff = any((root / name).is_file() for name in ("ruff.toml", ".ruff.toml"))
    project = root / "pyproject.toml"
    if not ruff and project.is_file():
        ruff = bool(re.search(r"^\s*\[tool\.ruff\]", project.read_text(), re.MULTILINE))
    extensions = {Path(path).suffix for path in paths}
    if not (
        prettier
        and extensions
        & {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".jsonc", ".css", ".html"}
        or dprint
        and ".md" in extensions
        or ruff
        and ".py" in extensions
        or ".zig" in extensions
    ):
        return True, ""
    sibling = Path(__file__).resolve().with_name("format_repo.py")
    if not sibling.is_file():
        raise Blocked(
            "formatting check failed: sibling format_repo.py not found alongside git_land.py"
        )
    spec = importlib.util.spec_from_file_location("workflow_format_repo", sibling)
    if spec is None or spec.loader is None:
        raise Blocked(f"formatting check failed: cannot load {sibling}")
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module.check_paths(root, paths)


def require_formatted(root: Path, target: str, *, head: str | None = None) -> None:
    """Check only changed regular files, keeping unconfigured standalone copies usable."""
    span = f"{target}..{head or 'HEAD'}"
    result = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "diff",
            "--raw",
            "--diff-filter=ACMRT",
            "--no-renames",
            "-z",
            span,
        ],
        capture_output=True,
    )
    if result.returncode:
        raise Blocked(
            f"formatting check failed: git diff: {result.stderr.decode(errors='replace')}"
        )
    records = result.stdout.split(b"\0")
    paths = []
    try:
        for index in range(0, len(records) - 1, 2):
            fields = records[index].split()
            if len(fields) != 5 or not fields[0].startswith(b":"):
                raise ValueError("invalid raw diff record")
            if fields[1] in (b"100644", b"100755"):
                paths.append(os.fsdecode(records[index + 1]))
        if not paths:
            return
        if not any(
            Path(path).suffix
            in {
                ".js",
                ".jsx",
                ".ts",
                ".tsx",
                ".mjs",
                ".cjs",
                ".json",
                ".jsonc",
                ".css",
                ".html",
                ".md",
                ".py",
                ".zig",
            }
            for path in paths
        ):
            return
        with pinned_format_checkout(root, head) if head else nullcontext(root) as checkout:
            ok, detail = check_format_paths(checkout, paths)
        if not ok:
            raise Blocked(f"formatting check failed for landing range {span}: {detail}")
    except (OSError, ValueError, ImportError) as error:
        raise Blocked(f"formatting check failed for landing range {span}: {error}") from error


@original_graph
def land(
    root: Path, target: str, approved: bool = False, final: bool = False, cleanup: bool = True
) -> str:
    old = require_branch(root, target)
    graph = _ORIGINAL_GRAPH.get()
    if graph is not None and graph[1] is not None:
        holder = holders(root).get(target)
        if holder is not None:
            reject_worktree_grafts(holder)
    created = ensure_branch(root)
    if target == "main" and pr_lane(root):
        raise pr_refusal(
            current_branch(root) or "HEAD", git(root, "rev-parse", "HEAD").stdout.strip()
        )
    plan = plan_slug(target)
    if session_branch(root, target) is None:
        return _join(
            [f"OK: on {target}; nothing to land", record_plans(root, {plan} if plan else ())]
        )
    require_clean(root, own=True)
    before = git(root, "rev-parse", "HEAD").stdout.strip()
    messages = [m for m in [created, sync(root, target)] if m]
    old = require_branch(root, target)
    head = git(root, "rev-parse", "HEAD").stdout.strip()
    span = f"{old}..{head}"
    pinned = subject_evidence_in_history(root, span)
    if pinned and not ancestor(root, old, head):
        raise Blocked(
            f"{target} advanced before subject exception evidence could land by fast-forward. "
            "Keep the evidence commit in this session and start a fresh session at the target tip."
        )
    count = int(git(root, "rev-list", "--count", span).stdout.strip())
    if count == 0:
        messages.append(f"OK: nothing to land on {target}")
        if final:
            messages.append(mark_done(root))
        messages.append(record_plans(root, {plan} if plan else ()))
        return _join(messages)
    if target == "main" and not approved:
        paths = git(root, "diff", "--name-only", "-z", f"{old}...{head}").stdout.split("\0")
        outside = [path for path in paths if path and not path.startswith("specification/")]
        if outside:
            raise Blocked(
                "Landing on main is limited to specification/ paths without maintainer approval; "
                f"outside paths: {', '.join(outside[:10])}",
                remedy=(
                    "decision",
                    "maintainer approval is needed to land non-specification paths on main; once "
                    "approved, run `bun run git:land main --maintainer-approved --worktree <qroot>` "
                    "from any checkout of this repository (usually the primary checkout, <primary>).",
                ),
            )
    if pinned:
        require_formatted(root, old, head=head)
    else:
        require_formatted(root, target)
    holder = holders(root).get(target)
    if holder is not None:
        if pinned and (current_branch(holder) != target or require_branch(holder, target) != old):
            raise Blocked(f"{target} holder moved before subject exception evidence could land")
        result = git_mutate(
            holder,
            "merge",
            "--ff-only",
            head,
            check=False,
            merge=True,
            note=f"target holder: {target} is checked out in {holder}",
        )
        if result.returncode:
            raise Blocked(
                f"Could not fast-forward {target} in {holder}:\n{(result.stderr or result.stdout).strip()}",
                remedy=(
                    "operator",
                    f"run `git -C {holder} status`, commit or move the conflicting changes in "
                    f"{holder}, then run `<wcmd>` from any checkout of this repository "
                    "(usually the primary checkout, <primary>).",
                ),
            )
    else:
        git_mutate(root, "update-ref", f"refs/heads/{target}", head, old, probe=True)
    where = f" in {holder}" if holder else ""
    messages.append(f"OK: landed {count} commit(s) on {target}{where} at {head[:12]}")
    if final:
        messages.append(mark_done(root))
    slugs = {plan} if plan else set()
    if target == "main":
        subjects = git(root, "log", "--no-merges", "--format=%s", f"{old}..{head}").stdout
        slugs = subject_slugs(subjects.splitlines())
    messages.append(record_plans(root, slugs))
    if target == "main" and approved:
        records, note = record_integrations(root, before, old, head)
        messages.append(note)
        if cleanup and records:
            messages.extend(integration_cleanup(root, head, records))
    return _join(messages)


def record_integrations(
    root: Path, before: str, old: str, new: str
) -> tuple[list[dict[str, str]], str | None]:
    """Record each plan/<slug> whose tip this land integrated; return the records and any NOTE.

    BEFORE is the session HEAD before the land rebased it, OLD and NEW are main before and after.
    A tip that was an ancestor of BEFORE and not of OLD had every commit replayed onto main.
    """
    records = []
    refs = git(root, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/")
    for line in refs.stdout.splitlines():
        name, tip = line.split()
        slug = plan_slug(name)
        if slug and ancestor(root, tip, before) and not ancestor(root, tip, old):
            records.append(
                {
                    "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "slug": slug,
                    "plan_sha": tip,
                    "main_sha": new,
                }
            )
    if not records:
        return [], None
    path = _common_dir(root) / INTEGRATIONS
    try:
        for record in records:
            append_json_line(path, record)
    except OSError as exc:
        slugs = ", ".join(sorted(r["slug"] for r in records))
        return records, (
            f"NOTE: could not record the integration of {slugs} in {path} ({exc}); "
            "git:tidy may not recognise it"
        )
    return records, None


def _plans_label(slugs: list[str]) -> str:
    return f"plan {slugs[0]}" if len(slugs) == 1 else f"plans {', '.join(slugs)}"


def integration_cleanup(root: Path, new: str, records: list[dict[str, str]]) -> list[str]:
    """Best-effort removal of an integrated plan's finished leftovers; never raises or blocks."""
    lines: list[str] = []
    try:
        _cleanup(root, new, records, lines)
    except (Blocked, OSError, ValueError) as exc:
        first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        lines.append(f"NOTE: integration clean-up stopped: {first}; run bun run git:tidy later")
    return lines


def _cleanup(root: Path, new: str, records: list[dict[str, str]], lines: list[str]) -> None:
    now = time.time()
    here = root.resolve()
    primary = _common_dir(root).parent
    cache: dict = {}
    patterns = regenerable_patterns(root)
    log = RemovalLog(root, "land")

    def shared_branches() -> list[str]:
        refs = git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
        return [b for b in refs.stdout.splitlines() if is_shared(b)]

    def is_merged(rev: str) -> bool:
        return merged(root, rev, shared_branches())

    def integrated(slug: str) -> bool:
        return plan_integrated(root, slug, new, records, cache)

    def delete_branch(name: str, sha: str, reason: str) -> bool:
        result = git(root, "branch", "-D", name, check=False)
        if result.returncode:
            first = (result.stderr or result.stdout).strip().splitlines() or ["failed"]
            lines.append(f"NOTE: could not remove {name}: {first[0]}; run bun run git:tidy later")
            return False
        lines.append(
            f"CLEANUP: deleted branch {name} (was {sha[:12]}; restore with `git branch {name} {sha[:12]}`)"
        )
        log.add("branch", None, name, sha, reason)
        return True

    removed_paths: set[Path] = set()
    deleted: set[str] = set()
    for slug in sorted({r["slug"] for r in records}):
        plan = f"plan/{slug}"
        if not plan_archived(root, slug, new, cache):
            lines.append(f"CLEANUP: kept {plan}: plan not archived on main")
            continue
        held = holders(root)
        for entry in sorted(_worktree_records(root), key=lambda e: e["worktree"]):
            path = Path(entry["worktree"]).resolve()
            branch = entry.get("branch", "").removeprefix("refs/heads/")
            if (
                path == primary
                or "locked" in entry
                or "prunable" in entry
                or (branch and is_shared(branch))
                or not entry.get("HEAD")
            ):
                continue
            slugs = sorted(plan_attribution(path))
            if slug not in slugs:
                continue
            owner = _owner(path, primary, branch)
            unfinished = [s for s in slugs if not integrated(s)]
            if path == here:
                lines.append(f"CLEANUP: kept {path}: this session's worktree")
                continue
            if owner:
                lines.append(f"CLEANUP: kept {path}: owned by {owner}: archive the session there")
                continue
            if unfinished:
                lines.append(
                    f"CLEANUP: kept {path}: also attributed to unfinished {_plans_label(unfinished)}"
                )
                continue
            verdict, reason, unusual = _assess(
                entry, is_merged, now, 48 * 3600, False, primary, integrated, patterns
            )
            if verdict == "remove" and unusual:
                verdict, reason = (
                    "keep",
                    f"ignored paths not on the regenerable list: {_needed(unusual)}",
                )
            if verdict != "remove":
                lines.append(f"CLEANUP: kept {path}: {reason}")
                continue
            result = git(root, "worktree", "remove", str(path), check=False)
            if result.returncode:
                first = (result.stderr or result.stdout).strip().splitlines() or ["failed"]
                lines.append(
                    f"NOTE: could not remove {path}: {first[0]}; run bun run git:tidy later"
                )
                continue
            lines.append(f"CLEANUP: removed worktree {path} ({reason})")
            log.add("worktree", path, branch, entry["HEAD"], reason)
            removed_paths.add(path)
            tip = _tip(root, branch) if branch else None
            if tip and is_merged(tip):
                if delete_branch(branch, tip, "merged session branch of a removed worktree"):
                    deleted.add(branch)
        depends = plan_depends(root, slug, shared_branches())
        held = holders(root)
        refs = git(root, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/")
        for line in refs.stdout.splitlines():
            name, sha = line.split()
            if is_shared(name) or name in held or name in deleted or not depends(sha):
                continue
            if delete_branch(name, sha, f"commits only reachable from {plan}"):
                deleted.add(name)
        if plan in held:
            lines.append(
                f"CLEANUP: kept {plan}: checked out in {held[plan]}; run git:release there"
            )
            continue
        needed = dependants(root, slug, removed_paths, deleted, shared_branches())
        if needed:
            lines.append(
                f"CLEANUP: kept {plan}: still needed by {_needed(needed)}; "
                "git:tidy deletes it once they are gone"
            )
            continue
        tip = _tip(root, plan)
        if tip and delete_branch(plan, tip, "plan archived and integrated"):
            deleted.add(plan)
    lines.extend(log.notes())


def status(root: Path) -> str:
    held = holders(root)
    branches = git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads/").stdout.split()
    lines = []
    for branch in branches:
        if is_shared(branch):
            lines.append(f"{branch}: {held.get(branch, 'not checked out')}")
    return "\n".join(lines) or "No shared branches"


def _common_dir(root: Path) -> Path:
    return Path(
        git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    ).resolve()


def is_primary(root: Path) -> bool:
    return _common_dir(root).parent == root.resolve()


def release(root: Path) -> str:
    """Free a shared branch at the end of a session so the next agent can use it."""
    branch = current_branch(root)
    if branch is None or not is_shared(branch):
        return f"OK: nothing to release ({branch or 'detached HEAD'})"
    primary = is_primary(root)
    if primary and branch == "main":
        return "OK: primary checkout stays on main"
    require_clean(root)
    if primary:
        git(root, "switch", "main")
        return f"OK: released {branch}; primary checkout is back on main"
    git(root, "switch", "--detach")
    return f"OK: released {branch} (HEAD detached)"


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return 0.0


def _span(seconds: float) -> str:
    hours = max(seconds, 0) / 3600
    return f"{hours / 24:.1f}d" if hours >= 48 else f"{hours:.1f}h"


def _temp_roots() -> list[Path]:
    """Resolved temporary directories whose worktrees no app manages."""
    names = ["/tmp", "/private/tmp", tempfile.gettempdir(), os.environ.get("TMPDIR")]
    roots: list[Path] = []
    for name in names:
        if name and (resolved := Path(name).resolve()) not in roots:
            roots.append(resolved)
    return roots


def _owner(path: Path, primary: Path, branch: str | None = None) -> str | None:
    """None for workflow-owned worktrees; otherwise the harness or tool that owns it."""
    if path.is_relative_to(primary / ".worktrees"):
        return None
    apps = primary / ".claude" / "worktrees"
    if path.parent == apps and path.name.startswith("agent-") and branch == f"worktree-{path.name}":
        return None  # Claude subagent worktree: no app manages or archives it
    if path.is_relative_to(apps):
        return "the Claude app"
    if ".codex" in path.parts:
        return "Codex"
    if any(path.is_relative_to(root) for root in _temp_roots()):
        return None
    return "another tool"


def _worktree_records(root: Path) -> list[dict[str, str]]:
    records, record = [], {}
    for line in git(root, "worktree", "list", "--porcelain").stdout.splitlines() + [""]:
        if line:
            key, _, value = line.partition(" ")
            record[key] = value
        elif record:
            records.append(record)
            record = {}
    return records


def merged(root: Path, rev: str, shared: list[str] | None = None) -> bool:
    """True when REV is an ancestor of a shared branch. Ancestry only, never patch equivalence."""
    if shared is None:
        shared = [
            b
            for b in git(
                root, "for-each-ref", "--format=%(refname:short)", "refs/heads/"
            ).stdout.splitlines()
            if is_shared(b)
        ]
    return any(ancestor(root, rev, b) for b in shared)


def read_integrations(root: Path) -> list[dict[str, str]]:
    """Valid lines of the integration record; anything else is ignored."""
    try:
        text = (_common_dir(root) / INTEGRATIONS).read_text(encoding="utf-8")
    except (OSError, UnicodeError, Blocked):
        return []
    sha = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
    records = []
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if (
            isinstance(record, dict)
            and set(record) == {"time", "slug", "plan_sha", "main_sha"}
            and all(isinstance(v, str) for v in record.values())
            and _SLUG.fullmatch(record["slug"])
            and sha.fullmatch(record["plan_sha"])
            and sha.fullmatch(record["main_sha"])
        ):
            records.append(record)
    return records


def _tip(root: Path, branch: str) -> str | None:
    result = git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False)
    return result.stdout.strip() if not result.returncode else None


def plan_archived(root: Path, slug: str, revision: str = "main", cache: dict | None = None) -> bool:
    """True when REVISION holds a valid archived plan and index row for SLUG."""
    key = ("archived", slug, revision, _tip(root, f"plan/{slug}"))
    if cache is not None and key in cache:
        return cache[key]
    try:
        plan_at(root, revision, f"plan/{slug}", archived=True)
        result = True
    except (Blocked, ValueError, OSError):
        result = False
    if cache is not None:
        cache[key] = result
    return result


def plan_integrated(
    root: Path, slug: str, revision: str = "main", records=(), cache: dict | None = None
) -> bool:
    """True when the plan is archived in REVISION and plan/SLUG is gone or provably contained."""
    tip = _tip(root, f"plan/{slug}")
    key = ("integrated", slug, revision, tip)
    if cache is not None and key in cache:
        return cache[key]
    result = False
    if plan_archived(root, slug, revision, cache):
        if tip is None or ancestor(root, tip, revision):
            result = True
        elif any(
            r.get("slug") == slug
            and r.get("plan_sha") == tip
            and ancestor(root, r["main_sha"], revision)
            for r in (*records, *read_integrations(root))
        ):
            result = True
        else:
            cherry = git(root, "cherry", revision, f"plan/{slug}", check=False)
            result = cherry.returncode == 0 and not any(
                line.startswith("+") for line in cherry.stdout.splitlines()
            )
    if cache is not None:
        cache[key] = result
    return result


def regenerable_patterns(root: Path) -> list[str]:
    """Default regenerable ignored paths plus every agent-workflow.tidyRegenerable value."""
    extra = git(root, "config", "--get-all", "agent-workflow.tidyRegenerable", check=False)
    return [*REGENERABLE, *(p for p in extra.stdout.splitlines() if p.strip())]


def is_regenerable(entry: str, patterns: list[str]) -> bool:
    """Match one `!!` status entry against PATTERNS (see `REGENERABLE`)."""
    if len(entry) > 1 and entry.startswith('"') and entry.endswith('"'):
        entry = entry[1:-1]
    is_dir = entry.endswith("/")
    name = entry.rstrip("/")
    for pattern in patterns:
        if pattern.endswith("/"):
            if not is_dir:
                continue
            pattern = pattern.rstrip("/")
        target = name.rsplit("/", 1)[-1] if "/" not in pattern else name
        if fnmatch.fnmatchcase(target, pattern):
            return True
    return False


def plan_depends(root: Path, slug: str, shared: list[str] | None = None):
    """A predicate: does a commit depend on plan/SLUG (in it, and in no other shared branch)?"""
    plan = f"plan/{slug}"
    if shared is None:
        shared = [
            b
            for b in git(
                root, "for-each-ref", "--format=%(refname:short)", "refs/heads/"
            ).stdout.splitlines()
            if is_shared(b)
        ]
    others = [b for b in shared if b != plan]

    def depends(commit: str) -> bool:
        return ancestor(root, commit, plan) and not any(ancestor(root, commit, b) for b in others)

    return depends


def dependants(
    root: Path,
    slug: str,
    removed_paths: set[Path],
    deleted_branches: set[str],
    shared: list[str] | None = None,
) -> list[str]:
    """Worktrees and local branches that would be stranded if plan/SLUG were deleted."""
    depends = plan_depends(root, slug, shared)
    paths = []
    for entry in _worktree_records(root):
        path = Path(entry["worktree"]).resolve()
        if "prunable" in entry or path in removed_paths or not entry.get("HEAD"):
            continue
        if depends(entry["HEAD"]):
            paths.append(str(path))
    names = []
    refs = git(root, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/")
    for line in refs.stdout.splitlines():
        name, sha = line.split()
        if not is_shared(name) and name not in deleted_branches and depends(sha):
            names.append(name)
    return [*sorted(paths), *sorted(names)]


def _needed(items: list[str]) -> str:
    return ", ".join(items[:5]) + (", …" if len(items) > 5 else "")


def append_json_line(path: Path, record: dict) -> None:
    """Append one JSON line with a single write; refuses a symlink. Raises OSError on failure."""
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, (json.dumps(record) + "\n").encode("utf-8"))
    finally:
        os.close(fd)


class RemovalLog:
    """Append-only JSON Lines log of removals; a write failure is noted once and never blocks."""

    def __init__(self, root: Path, source: str):
        self.path = _common_dir(root) / TIDY_LOG
        self.source = source
        self.error: str | None = None

    def add(self, kind: str, path, branch, sha, reason: str) -> None:
        record = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source": self.source,
            "kind": kind,
            "path": None if path is None else str(path),
            "branch": branch or None,
            "sha": sha or None,
            "reason": reason,
        }
        try:
            append_json_line(self.path, record)
        except OSError as exc:
            self.error = self.error or str(exc)

    def notes(self) -> list[str]:
        if self.error is None:
            return []
        return [f"NOTE: could not append to the removal log {self.path} ({self.error})"]


def _assess(
    entry: dict[str, str],
    merged,
    now: float,
    min_idle: float,
    include_harness: bool,
    primary: Path,
    integrated=None,
    patterns: list[str] | None = None,
) -> tuple[str, str, list[str]]:
    """Return (verdict, reason, non-regenerable ignored paths) for one linked worktree.

    The verdict is keep, harness or remove. INTEGRATED, when given, maps a slug to whether that
    plan is archived and integrated; it lets a workflow-owned worktree finish after DONE_GRACE.
    """
    path = Path(entry["worktree"]).resolve()
    gitdir = Path(git(path, "rev-parse", "--absolute-git-dir").stdout.strip())
    # Read activity before running status, which must not refresh the index itself.
    commits = max(_mtime(gitdir / "HEAD"), _mtime(gitdir / "logs" / "HEAD"))
    activity = max(commits, _mtime(gitdir / "index"), _mtime(path))
    if not merged(entry["HEAD"]):
        return "keep", "unmerged commits", []
    status = git(path, "--no-optional-locks", "status", "--porcelain", "--ignored", check=False)
    if status.returncode:
        return "keep", f"git status failed: {status.stderr.strip()}", []
    changes = status.stdout.splitlines()
    if any(not line.startswith("!!") for line in changes):
        return "keep", "uncommitted changes", []
    owner = _owner(path, primary, entry.get("branch", "").removeprefix("refs/heads/"))
    slugs = sorted(plan_attribution(path)) if owner is None and integrated else []
    finished = bool(slugs) and all(integrated(s) for s in slugs)
    plans = f"plan {slugs[0]}" if len(slugs) == 1 else f"plans {', '.join(slugs)}"
    marker = _mtime(gitdir / DONE_MARKER)
    if marker and marker >= commits and now - marker >= DONE_GRACE:
        reason = f"final land {_span(now - marker)} ago"
    elif finished and now - activity >= DONE_GRACE:
        reason = f"{plans} archived and integrated; idle {_span(now - activity)}"
    elif now - activity >= min_idle:
        reason = f"idle {_span(now - activity)}"
    elif marker and marker >= commits:
        return (
            "keep",
            f"final land {_span(now - marker)} ago; removable after {_span(DONE_GRACE)}",
            [],
        )
    elif finished:
        return (
            "keep",
            f"{plans} archived and integrated; removable after {_span(DONE_GRACE)} idle",
            [],
        )
    else:
        return (
            "keep",
            f"active {_span(now - activity)} ago; removable after {_span(min_idle)} idle or a final land",
            [],
        )
    ignored = [line[3:] for line in changes if line.startswith("!!")]
    if ignored:
        reason += f"; deletes {len(ignored)} ignored path(s)"
    unusual = [e for e in ignored if not is_regenerable(e, patterns or list(REGENERABLE))]
    if owner and not include_harness:
        return (
            "harness",
            f"{reason}; owned by {owner}: archive the session there, or re-run with --include-harness",
            unusual,
        )
    return "remove", reason, unusual


def tidy(
    root: Path,
    apply: bool = False,
    min_idle_hours: float = 48,
    include_harness: bool = False,
    now: float | None = None,
) -> str:
    """List (dry run, saving the list) or remove finished linked worktrees and merged session branches.

    Merged and clean is not enough: a session that has just started or just landed is both.
    A worktree must also carry a final-land marker, have been idle for MIN_IDLE_HOURS, or be
    workflow-owned with every attributed plan archived and integrated and an hour idle.
    --apply acts only on items the saved dry run listed and that are unchanged since.
    """
    now = time.time() if now is None else now
    min_idle = min_idle_hours * 3600
    branches = git(
        root, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads/"
    ).stdout.splitlines()
    shared = [line.split()[0] for line in branches if is_shared(line.split()[0])]

    def is_merged(rev: str) -> bool:
        return merged(root, rev, shared)

    cache: dict = {}
    patterns = regenerable_patterns(root)
    log = RemovalLog(root, "tidy")
    here = root.resolve()
    common = Path(
        git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    ).resolve()
    primary = common.parent
    plan_path = common / TIDY_PLAN
    planned: dict[str, list] = {"worktrees": [], "branches": [], "plan_branches": []}
    if apply:
        try:
            saved = json.loads(plan_path.read_text())
        except FileNotFoundError:
            raise Blocked(
                "No saved dry run; run `bun run git:tidy` first and check its list"
            ) from None
        except (OSError, ValueError) as exc:
            raise Blocked(f"Cannot read the saved dry run {plan_path}: {exc}") from exc
        if now - saved.get("created", 0) > PLAN_MAX_AGE:
            raise Blocked(
                f"The saved dry run is older than {_span(PLAN_MAX_AGE)}; run `bun run git:tidy` again"
            )
        planned = {key: saved.get(key, []) for key in ("worktrees", "branches", "plan_branches")}

    lines, plan, removed, prune = (
        [],
        {"created": now, "worktrees": [], "branches": [], "plan_branches": []},
        set(),
        False,
    )
    removed_paths: set[Path] = set()
    deleted_branches: set[str] = set()
    prunable: list[dict[str, str]] = []
    for entry in _worktree_records(root):
        path = Path(entry["worktree"]).resolve()
        branch = entry.get("branch", "").removeprefix("refs/heads/")
        if path == primary or path == here or (branch and is_shared(branch)) or "locked" in entry:
            continue
        if "prunable" in entry:
            prune = True
            prunable.append(entry)
            lines.append(f"prune record for missing worktree {path}")
            continue
        verdict, reason, unusual = _assess(
            entry,
            is_merged,
            now,
            min_idle,
            include_harness,
            primary,
            lambda slug: plan_integrated(root, slug, cache=cache),
            patterns,
        )
        if verdict != "remove":
            lines.append(f"{verdict} {path}: {reason}")
            continue
        item = [str(path), entry["HEAD"]]
        plan["worktrees"].append(item)
        if not apply:
            lines.append(f"remove worktree {path}: {reason}")
            if unusual:
                lines.append(f"  ignored but not regenerable: {_needed(unusual)}")
            removed.add(branch)
            removed_paths.add(path)
        elif item not in planned["worktrees"]:
            lines.append(f"skip {path}: not in the saved dry run")
        else:
            result = git(root, "worktree", "remove", str(path), check=False)
            if result.returncode:
                lines.append(f"failed to remove {path}: {(result.stderr or result.stdout).strip()}")
            else:
                lines.append(f"removed worktree {path} ({reason})")
                log.add("worktree", path, branch, entry["HEAD"], reason)
                removed.add(branch)
                removed_paths.add(path)
    for path, head in planned["worktrees"]:
        if apply and [path, head] not in plan["worktrees"]:
            lines.append(f"skip {path}: changed since the dry run")
    if prune and apply:
        pruned = git(root, "worktree", "prune", check=False)
        if pruned.returncode:
            lines.append(f"failed to prune: {(pruned.stderr or pruned.stdout).strip()}")
        else:
            remaining = {r["worktree"] for r in _worktree_records(root)}
            for entry in prunable:
                if entry["worktree"] not in remaining:
                    log.add(
                        "prune",
                        entry["worktree"],
                        entry.get("branch", "").removeprefix("refs/heads/"),
                        entry.get("HEAD"),
                        "missing worktree record pruned",
                    )

    held = holders(root)
    for line in branches:
        branch, sha = line.split()
        if is_shared(branch) or (branch in held and branch not in removed) or not is_merged(branch):
            continue
        item = [branch, sha]
        plan["branches"].append(item)
        if not apply:
            lines.append(f"delete branch {branch} (at {sha[:12]})")
            deleted_branches.add(branch)
        elif item not in planned["branches"]:
            lines.append(f"skip branch {branch}: not in the saved dry run")
        elif branch in held:
            lines.append(f"skip branch {branch}: still checked out in {held[branch]}")
        else:
            git(root, "branch", "-D", branch)
            lines.append(
                f"deleted branch {branch} (was {sha[:12]}; restore with `git branch {branch} {sha[:12]}`)"
            )
            log.add("branch", None, branch, sha, "merged into a shared branch and not checked out")
            deleted_branches.add(branch)
    for branch, sha in planned["branches"]:
        if apply and [branch, sha] not in plan["branches"]:
            lines.append(f"skip branch {branch}: changed since the dry run")

    for line in sorted(branches):
        branch, sha = line.split()
        slug = plan_slug(branch)
        if slug is None or not plan_archived(root, slug, cache=cache):
            continue
        if not plan_integrated(root, slug, cache=cache):
            lines.append(
                f"keep {branch}: plan archived, but main does not provably contain its commits; "
                f"compare with `git cherry -v main {branch}`, then delete it by hand with "
                f"`git branch -D {branch}`"
            )
            continue
        if branch in held:
            lines.append(f"keep {branch}: checked out in {held[branch]}; run git:release there")
            continue
        needed = dependants(root, slug, removed_paths, deleted_branches, shared)
        if needed:
            verb = "skip plan branch" if apply else "keep"
            lines.append(f"{verb} {branch}: still needed by {_needed(needed)}")
            continue
        item = [branch, sha]
        plan["plan_branches"].append(item)
        if not apply:
            lines.append(
                f"delete plan branch {branch} (at {sha[:12]}): plan archived and integrated"
            )
        elif item not in planned["plan_branches"]:
            lines.append(f"skip plan branch {branch}: not in the saved dry run")
        else:
            git(root, "branch", "-D", branch)
            lines.append(
                f"deleted branch {branch} (was {sha[:12]}; restore with `git branch {branch} {sha[:12]}`)"
            )
            log.add("branch", None, branch, sha, "plan archived and integrated")
    for branch, sha in planned["plan_branches"]:
        if apply and [branch, sha] not in plan["plan_branches"]:
            lines.append(f"skip plan branch {branch}: changed since the dry run")

    lines.extend(log.notes())
    actionable = plan["worktrees"] or plan["branches"] or plan["plan_branches"] or prune
    try:
        if apply or not actionable:
            plan_path.unlink(missing_ok=True)
        else:
            plan_path.write_text(json.dumps(plan, indent=1) + "\n")
            lines.append("Dry run saved: re-run with --apply to remove only the items above")
    except OSError as exc:
        lines.append(
            f"NOTE: could not update the saved dry run {plan_path} ({exc}); --apply needs it"
        )
    return "\n".join(lines) or "OK: nothing to tidy"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("sync", "land"):
        command = sub.add_parser(name)
        command.add_argument("target")
        command.add_argument("--maintainer-approved", action="store_true")
        command.add_argument("--expect-plan")
        command.add_argument("--expect-main")
        command.add_argument(
            "--worktree", metavar="SPEC", help="act on this worktree (path, folder name or branch)"
        )
        if name == "sync":
            command.add_argument(
                "--create", action="store_true", help="create a missing plan/<slug> from main"
            )
            command.add_argument("--refresh-from-main", action="store_true")
        if name == "land":
            command.add_argument(
                "--final", action="store_true", help="mark this worktree finished for tidy"
            )
            command.add_argument(
                "--no-cleanup",
                action="store_true",
                help="skip the clean-up that follows an approved integration into main",
            )
            command.add_argument("--ff-only", action="store_true")
            command.add_argument("--from-plan")
            command.add_argument("--expect-main-holder", choices=("primary", "unheld"))
    sub.add_parser("status")
    release_parser = sub.add_parser("release")
    release_parser.add_argument(
        "--worktree", metavar="SPEC", help="act on this worktree (path, folder name or branch)"
    )
    tidy_parser = sub.add_parser("tidy")
    tidy_parser.add_argument(
        "--apply", action="store_true", help="remove the unchanged items of the saved dry run"
    )
    tidy_parser.add_argument(
        "--min-idle",
        type=float,
        default=48,
        metavar="HOURS",
        help="idle time before removal (default 48)",
    )
    tidy_parser.add_argument(
        "--include-harness", action="store_true", help="also remove worktrees an app owns"
    )
    args = parser.parse_args(argv)
    root = None
    try:
        spec = getattr(args, "worktree", None)
        if spec is None:
            root = repo_root(Path.cwd())
        else:
            root = resolve_worktree(Path.cwd(), spec)
            if args.command in {"sync", "land"}:
                holder = holders(root).get(args.target)
                if holder is not None and holder.resolve() == root:
                    raise Blocked(
                        f"{root} holds {args.target}; pass the session worktree to --worktree instead"
                    )
            print(f"worktree: {root} ({current_branch(root) or 'detached'})")
        mutation = args.command in {"sync", "land", "release"} or (
            args.command == "tidy" and args.apply
        )
        with git_operation_lock(root) if mutation else nullcontext():
            if args.command == "sync":
                if args.refresh_from_main:
                    if args.create or not args.expect_plan or not args.expect_main:
                        raise Blocked("Refresh requires both pins and cannot use --create")
                    print(
                        refresh_from_main(
                            root,
                            args.target,
                            args.maintainer_approved,
                            args.expect_plan,
                            args.expect_main,
                        )
                    )
                else:
                    if args.maintainer_approved or args.expect_plan or args.expect_main:
                        raise Blocked("Refresh options require --refresh-from-main")
                    print(sync_command(root, args.target, args.create))
            elif args.command == "land":
                if args.ff_only:
                    if args.no_cleanup:
                        raise Blocked("--no-cleanup cannot be combined with --ff-only")
                    if args.final or not all(
                        (
                            args.from_plan,
                            args.expect_plan,
                            args.expect_main,
                            args.expect_main_holder,
                        )
                    ):
                        raise Blocked(
                            "Pinned publication requires a plan, both pins and holder mode; --final is incompatible"
                        )
                    print(
                        publish_plan(
                            root,
                            args.target,
                            args.maintainer_approved,
                            args.from_plan,
                            args.expect_plan,
                            args.expect_main,
                            args.expect_main_holder,
                        )
                    )
                else:
                    if (
                        args.from_plan
                        or args.expect_plan
                        or args.expect_main
                        or args.expect_main_holder
                    ):
                        raise Blocked("Pinned publication options require --ff-only")
                    print(
                        land(
                            root,
                            args.target,
                            args.maintainer_approved,
                            args.final,
                            not args.no_cleanup,
                        )
                    )
            elif args.command == "status":
                print(status(root))
            elif args.command == "tidy":
                print(tidy(root, args.apply, args.min_idle, args.include_harness))
            else:
                print(release(root))
    except GitWriteDenied as exc:
        print(f"GIT WRITE DENIED: {exc}", file=sys.stderr)
        remedy = exc.remedy
        if remedy is None and args.command in {"sync", "land"}:
            remedy = (
                "operator",
                "approve this one command for a single replay, or run `<wcmd>` yourself from any "
                "checkout of this repository (usually the primary checkout, <primary>), then "
                "tell the agent it ran.",
            )
        _print_remedy(remedy, argv, root)
        return 1
    except Blocked as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        _print_remedy(exc.remedy, argv, root)
        return 1
    return 0


def _worktree_command(argv: list[str]) -> list[str]:
    """ARGV with any --worktree option (or argparse abbreviation) removed."""
    kept: list[str] = []
    skip = False
    for token in argv:
        if skip:
            skip = False
            continue
        option, equals, _ = token.partition("=")
        if len(option) >= 3 and option.startswith("--w") and "--worktree".startswith(option):
            skip = not equals
            continue
        kept.append(token)
    return kept


def _print_remedy(
    remedy: tuple[str, str] | None, argv: list[str] | None, root: Path | None
) -> None:
    """Print the final `REMEDY: <actor>: <text>` line.

    Fills <cmd> and <root>, plus <wcmd> (the command re-targeted with `--worktree <root>`),
    <qroot> (the shell-quoted root), <primary> (the primary checkout) and <qprimary> (the same,
    shell-quoted, or the literal `<primary checkout>` when the lookup fails).
    """
    if remedy is None or root is None:
        return
    actor, text = remedy
    given = sys.argv[1:] if argv is None else argv
    command = "bun run git:" + shlex.join(given)
    retargeted = "bun run git:" + shlex.join([*_worktree_command(given), "--worktree", str(root)])
    try:
        primary = _worktree_records(root)[0]["worktree"]
        qprimary = shlex.quote(primary)
    except (Blocked, IndexError, KeyError, OSError):
        primary = "the primary checkout"
        qprimary = "<primary checkout>"
    for placeholder, value in (
        ("<wcmd>", retargeted),
        ("<qroot>", shlex.quote(str(root))),
        ("<qprimary>", qprimary),
        ("<primary>", primary),
        ("<cmd>", command),
        ("<root>", str(root)),
    ):
        text = text.replace(placeholder, value)
    print(f"REMEDY: {actor}: {text}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
