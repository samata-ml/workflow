#!/usr/bin/env python3
"""Task dependency and completion gate for approved Markdown implementation plans."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import stat
import subprocess
import sys
import tempfile
import uuid

# Fail closed on stale / missing independent review; never use a status-only gate.
REVIEW_SCRIPTS = Path(__file__).resolve().parents[2] / "verify-plan" / "scripts"
sys.path.insert(0, str(REVIEW_SCRIPTS))
import script_verification  # noqa: E402
import review_gate  # noqa: E402
import plan_history  # noqa: E402
from markdown_literals import literal_evidence  # noqa: E402
from plan_operations import (  # noqa: E402
    assert_readable,
    checked_path,
    operation,
    plan_root,
    read_bytes,
    replace as replace_record,
)
from plan_structure import (  # noqa: E402
    ESCALATION_ITEM,
    GLOB_CHARS,
    REVIEW_ITEM,
    TASK_HEADING,
    brief_requirements,
    parse_path_field,
    scope_rules,
    section_span,
    task_blocks,
)

STATUS_LINE = re.compile(
    r"^\*\*Status:\*\* (stub|draft|ready-for-review|ready|implemented|archived) \| \*\*Updated:\*\* (\S+)$"
)
DEPENDS = re.compile(r"^- \*\*Depends on:\*\*\s*(.+)$", re.MULTILINE)
PROGRESS = re.compile(r"^- \*\*Progress:\*\*\s*\[([ xX])\]\s*(.+)$", re.MULTILINE)
CHECKBOX = re.compile(r"^[ \t]*- \[([ xX])\] (.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Task:
    tid: str
    title: str
    depends: tuple[str, ...]
    done: bool
    open_criteria: tuple[str, ...]


def section(text: str, name: str) -> str:
    heading = re.search(rf"^## {re.escape(name)}\s*$", text, re.MULTILINE)
    if heading is None:
        raise ValueError(f"Missing section: ## {name}")
    following = re.search(r"^## ", text[heading.end() :], re.MULTILINE)
    return (
        text[heading.end() : heading.end() + following.start()]
        if following
        else text[heading.end() :]
    )


class RemedyError(ValueError):
    """A refusal that carries an (actor, text) remedy, printed as a final REMEDY: line.

    Remedy text may hold the literal placeholder <plan>, which main() fills in.
    """

    def __init__(self, message: str, remedy: tuple[str, str]):
        super().__init__(message)
        self.remedy = remedy


def status_remedy(status: str) -> tuple[str, str] | None:
    """The operator remedy for a plan status that implementation cannot start from."""
    if status in {"stub", "draft"}:
        text = "run `/create-plan <plan>` in a fresh session to finish the plan."
    elif status == "ready-for-review":
        text = "run `/verify-plan <plan>` in a fresh session to review the plan."
    elif status == "implemented":
        text = "run `/verify-implementation <plan>` in a fresh session to audit the plan."
    elif status == "archived":
        text = "<plan> is archived and closed; it needs no implementation."
    else:
        return None
    return ("operator", text)


def read_plan(path: Path, *, require_ready: bool = True) -> tuple[str, dict[str, Task], str]:
    review_gate.reject_reserved(path)
    assert_readable(plan_root(path))
    if not path.is_file():
        raise ValueError(f"Plan file does not exist: {path}")
    return parse_plan_text(review_gate.read(path), require_ready=require_ready)


def parse_plan_text(text: str, *, require_ready: bool = True) -> tuple[str, dict[str, Task], str]:
    try:
        review_gate.check(text, require_ready=require_ready)
    except ValueError as exc:
        if not require_ready or isinstance(exc, RemedyError):
            raise
        try:
            refused = review_gate.metadata(text)["status"]
        except ValueError:
            raise exc from None
        remedy = status_remedy(refused) if refused not in {"ready", "implemented"} else None
        if remedy is None:
            raise
        raise RemedyError(str(exc), remedy) from exc
    status = review_gate.metadata(text)["status"]

    tasks_text = section(text, "Implementation tasks")
    headings = list(TASK_HEADING.finditer(tasks_text))
    if not headings:
        raise ValueError("No tasks found under Implementation tasks")

    tasks: dict[str, Task] = {}
    for index, match in enumerate(headings):
        tid, title = match.groups()
        end = headings[index + 1].start() if index + 1 < len(headings) else len(tasks_text)
        block = tasks_text[match.start() : end]

        dep_match = DEPENDS.search(block)
        if dep_match is None:
            raise ValueError(f"{tid} is missing '**Depends on:**'")
        raw_deps = dep_match.group(1).strip()
        deps = (
            () if raw_deps.lower().startswith("none") else tuple(re.findall(r"\bT\d+\b", raw_deps))
        )
        if not raw_deps.lower().startswith("none") and not deps:
            raise ValueError(f"{tid} has unparseable Depends on value: {raw_deps}")

        prog_match = PROGRESS.search(block)
        if prog_match is None:
            raise ValueError(f"{tid} is missing '**Progress:**'")
        done = prog_match.group(1).lower() == "x"

        acc_match = re.search(
            r"^- \*\*Acceptance criteria:\*\*\s*\n(.*?)(?=^- \*\*|\Z)",
            block,
            re.MULTILINE | re.DOTALL,
        )
        criteria = CHECKBOX.findall(acc_match.group(1)) if acc_match else []
        if not criteria:
            raise ValueError(f"{tid} has no acceptance criteria checkboxes")
        open_criteria = tuple(label.strip() for marked, label in criteria if marked.lower() != "x")
        if done and open_criteria:
            raise ValueError(f"{tid} is marked complete while acceptance criteria remain unchecked")

        tasks[tid] = Task(tid, title.strip(), deps, done, open_criteria)

    for task in tasks.values():
        for dep in task.depends:
            if dep not in tasks:
                raise ValueError(f"{task.tid} depends on missing {dep}")
            if dep == task.tid:
                raise ValueError(f"{task.tid} cannot depend on itself")
    return status, tasks, text


MAIN_CONFLICT_ITEM = re.compile(
    r"^- \[[ xX]\] \*\*(R[1-9]\d*)\*\* `([^`]+)` `main-conflict`", re.MULTILINE
)


def main_conflict_entries(text: str) -> dict[str, str]:
    """Review fixes with the fixed `main-conflict` symbol, checked or not, as {ID: path}."""
    body = review_gate.sections(text).get("Review fixes", "")
    return {m.group(1): m.group(2) for m in MAIN_CONFLICT_ITEM.finditer(body)}


def review_items(text: str) -> dict[str, tuple[bool, str]]:
    body = review_gate.sections(text).get("Review fixes", "")
    return {m.group(2): (m.group(1).lower() == "x", m.group(3)) for m in REVIEW_ITEM.finditer(body)}


def escalations(text: str) -> set[str]:
    body = review_gate.sections(text).get("Escalations", "")
    return {m[3] for m in ESCALATION_ITEM.finditer(body) if m[1] == " "}


def _next_item_remedy(item: str, state: str) -> tuple[str, str]:
    return (
        "agent",
        "run `bun run plans:task <plan>` to select the next eligible item, unless the requester "
        f"named {item}; in that case stop and report that it is {state}.",
    )


def preflight(status: str, tasks: dict[str, Task], requested: str | None, text: str = "") -> str:
    fixes = review_items(text)
    blocked = escalations(text)
    if requested is None:
        requested = next((rid for rid, (done, _) in fixes.items() if not done), None)
        if requested is None:
            requested = next(
                (
                    task.tid
                    for task in tasks.values()
                    if not task.done and all(tasks[dep].done for dep in task.depends)
                ),
                None,
            )
        if requested is None:
            if all(task.done for task in tasks.values()):
                return "DONE: no open tasks or review fixes"
            raise ValueError("No eligible task found")
    if requested in blocked:
        raise RemedyError(
            f"{requested} blocked by an open escalation",
            (
                "decision",
                f"answer the open `## Escalations` item for {requested} in <plan>. "
                "An environment item is rerun at the next session start.",
            ),
        )
    if requested.startswith("R"):
        if requested not in fixes:
            raise ValueError(f"Unknown review fix {requested}")
        done, description = fixes[requested]
        if done:
            raise RemedyError(
                f"{requested} is already complete", _next_item_remedy(requested, "already complete")
            )
        if status not in {"ready", "implemented"}:
            raise ValueError(f"Plan status is {status}; review fix requires ready or implemented")
        return f"OK: {requested} — {description}"
    if status != "ready":
        message = f"Plan status is '{status}'; only ready plans may be implemented"
        remedy = status_remedy(status)
        raise RemedyError(message, remedy) if remedy else ValueError(message)
    if requested is not None:
        if requested not in tasks:
            raise ValueError(f"Unknown task {requested}")
        task = tasks[requested]
        if task.done:
            raise RemedyError(
                f"{requested} is already marked complete",
                _next_item_remedy(requested, "already complete"),
            )
        unmet = [dep for dep in task.depends if not tasks[dep].done]
        if unmet:
            raise RemedyError(
                f"{requested} has unmet prerequisite(s): {', '.join(unmet)}",
                _next_item_remedy(
                    requested, f"blocked by unmet prerequisite(s): {', '.join(unmet)}"
                ),
            )
        return f"OK: {task.tid} — {task.title}"

    for task in tasks.values():
        if not task.done and all(tasks[dep].done for dep in task.depends):
            return f"NEXT {task.tid} — {task.title}"
    if all(task.done for task in tasks.values()):
        raise ValueError(
            "All tasks are already marked complete; run --check-complete before closing"
        )
    raise ValueError("No eligible task found (check for cyclic task dependencies)")


def completion_gate(status: str, tasks: dict[str, Task], text: str) -> str:
    if status not in {"ready", "implemented"}:
        raise ValueError(
            f"Plan status is '{status}'; expected ready or implemented for closure check"
        )
    incomplete = [t.tid for t in tasks.values() if not t.done or t.open_criteria]
    if incomplete:
        raise ValueError("Unfinished task(s): " + ", ".join(incomplete))
    if any(not done for done, _ in review_items(text).values()):
        raise ValueError("Open review fixes remain")
    if escalations(text):
        raise ValueError("Open escalations remain")
    return "COMPLETE"


# ---------------------------------------------------------------------------
# Scope and hygiene gate
# ---------------------------------------------------------------------------

HYGIENE_PATTERN = re.compile(r":\s*any\b|\bas\s+any\b|@ts-ignore\b|@ts-expect-error\b")
DECLARATION = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type|const|let)\b"
)
HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
PLAN_README = "specification/plans/README.md"
UNMERGED = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}


def path_matches(path: str, entry: str) -> bool:
    if any(char in entry for char in GLOB_CHARS):
        return fnmatch.fnmatchcase(path, entry)
    if entry.endswith("/"):
        return path.startswith(entry)
    return path == entry or path.startswith(entry + "/")


@dataclass
class FilePatch:
    path: str
    snapshot: str
    binary: bool = False
    undecodable: bool = False
    added: list[tuple[int, str]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)


def unquote_git(token: bytes) -> bytes:
    body, out, i = token[1:-1], bytearray(), 0
    simple = {
        b"n": 10,
        b"t": 9,
        b'"': 34,
        b"\\": 92,
        b"a": 7,
        b"b": 8,
        b"f": 12,
        b"r": 13,
        b"v": 11,
    }
    while i < len(body):
        if body[i : i + 1] != b"\\":
            out.append(body[i])
            i += 1
            continue
        octal = re.match(rb"[0-7]{3}", body[i + 1 : i + 4])
        if octal:
            out.append(int(octal.group(0), 8))
            i += 4
        elif body[i + 1 : i + 2] in simple:
            out.append(simple[body[i + 1 : i + 2]])
            i += 2
        else:
            raise ValueError("Unrecognised quoting in Git diff header")
    return bytes(out)


def decode_path(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Undecodable path in Git output: {raw!r}") from exc


def header_path(rest: bytes) -> str:
    """Path from 'a/X b/X' (renames are disabled, so both sides are equal)."""
    if rest.startswith(b'"'):
        end = 1
        while end < len(rest) and not (
            rest[end : end + 1] == b'"' and rest[end - 1 : end] != b"\\"
        ):
            end += 1
        raw = unquote_git(rest[: end + 1])
        if not raw.startswith(b"a/"):
            raise ValueError("Unexpected Git diff header")
        return decode_path(raw[2:])
    half = (len(rest) - 5) // 2
    raw = rest[2 : 2 + half]
    if half < 1 or rest != b"a/" + raw + b" b/" + raw:
        raise ValueError("Unexpected Git diff header")
    return decode_path(raw)


def parse_patch(data: bytes, snapshot: str) -> list[FilePatch]:
    files: list[FilePatch] = []
    current: FilePatch | None = None
    in_hunk, new_line = False, 0
    for raw in data.split(b"\n"):
        if current is None and raw and not raw.startswith(b"diff --git "):
            # Fail closed: anything before the first file header (for example colour escapes) means unparsed output.
            raise ValueError("Unexpected Git diff output before file header")
        if raw.startswith(b"diff --git "):
            current = FilePatch(header_path(raw[len(b"diff --git ") :]), snapshot)
            files.append(current)
            in_hunk = False
            continue
        if current is None:
            continue
        if raw.startswith(b"GIT binary patch") or raw.startswith(b"Binary files "):
            current.binary, in_hunk = True, False
            continue
        hunk = HUNK.match(raw)
        if hunk:
            in_hunk, new_line = True, int(hunk.group(1))
            continue
        if not in_hunk or not raw or raw.startswith(b"\\"):
            continue
        try:
            line = raw[1:].decode("utf-8")
        except UnicodeDecodeError:
            current.undecodable = True
            line = raw[1:].decode("utf-8", errors="replace")
        if raw.startswith(b"+"):
            current.added.append((new_line, line))
            new_line += 1
        elif raw.startswith(b"-"):
            current.removed.append(line)
        else:
            new_line += 1
    return files


def hygiene_target(path: str) -> bool:
    if not path.endswith(".ts") or path.endswith((".test.ts", ".spec.ts")):
        return False
    return not any(part in {"test", "tests", "__tests__"} for part in path.split("/")[:-1])


# Pin every configuration key that changes the diff text parse_patch reads, so user or repository settings cannot skew it.
GIT_CONFIG_OVERRIDES = (
    "core.quotepath=false",
    "color.ui=never",
    "color.diff=never",
    "diff.noprefix=false",
    "diff.mnemonicPrefix=false",
    "diff.srcPrefix=a/",
    "diff.dstPrefix=b/",
    "diff.suppressBlankEmpty=false",
)


def run_git(root: Path, *args: str) -> bytes:
    overrides = [item for pair in GIT_CONFIG_OVERRIDES for item in ("-c", pair)]
    argv = ["git", "--no-optional-locks", *overrides, *args]
    try:
        proc = subprocess.run(argv, cwd=root, capture_output=True, shell=False, check=False)
    except OSError as exc:
        raise ValueError(f"Cannot run git: {exc}") from exc
    if proc.returncode != 0:
        raise ValueError(
            f"git {args[0]} failed: {proc.stderr.decode('utf-8', errors='replace').strip()}"
        )
    return proc.stdout


def repository_root(start: Path) -> Path:
    return Path(decode_path(run_git(start, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve()


def parse_status(data: bytes) -> list[tuple[str, list[str]]]:
    tokens = data.split(b"\0")
    entries: list[tuple[str, list[str]]] = []
    i = 0
    while i < len(tokens) and tokens[i]:
        token = tokens[i]
        xy, path = token[:2].decode("ascii", errors="replace"), decode_path(token[3:])
        paths = [path]
        if "R" in xy or "C" in xy:
            i += 1
            if i >= len(tokens) or not tokens[i]:
                raise ValueError("Malformed Git status rename entry")
            paths.append(decode_path(tokens[i]))
        entries.append((xy, paths))
        i += 1
    return entries


def untracked_patch(root: Path, rel: str) -> FilePatch | None:
    full = root / rel
    patch = FilePatch(rel, "untracked")
    if full.is_symlink():
        target = Path(os.path.realpath(full))
        if root != target and root not in target.parents:
            raise ValueError(f"Untracked symlink escapes the repository: {rel}")
        return None
    if full.is_dir() or not full.exists():
        return None
    data = full.read_bytes()
    if b"\0" in data:
        patch.binary = True
        return patch
    lines = data.split(b"\n")
    if lines[-1] == b"":
        lines.pop()  # trailing newline does not start another line
    for number, raw in enumerate(lines, start=1):
        try:
            patch.added.append((number, raw.decode("utf-8")))
        except UnicodeDecodeError:
            patch.undecodable = True
    return patch


def inspect_worktree(root: Path) -> tuple[set[str], list[FilePatch]]:
    run_git(root, "rev-parse", "--verify", "HEAD")
    entries = parse_status(run_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all"))
    changed: set[str] = set()
    patches: list[FilePatch] = []
    for xy, paths in entries:
        if xy in UNMERGED or "U" in xy:
            raise ValueError(f"Unmerged path in worktree: {paths[0]}")
        changed.update(paths)
        if xy == "??":
            patch = untracked_patch(root, paths[0])
            if patch is not None:
                patches.append(patch)
    flags = ("--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--binary")
    staged = parse_patch(run_git(root, "diff", "--cached", "HEAD", *flags), "staged")
    unstaged = parse_patch(run_git(root, "diff", *flags), "unstaged")
    for patch in staged + unstaged:
        changed.add(patch.path)
    return changed, staged + unstaged + patches


def merge_in_progress(root: Path) -> bool:
    return (
        subprocess.run(
            ["git", "rev-parse", "--quiet", "--verify", "MERGE_HEAD"],
            cwd=root,
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


def inspect_merge(root: Path) -> tuple[set[str], list[FilePatch]]:
    """Changed paths and patches of a merge in progress, against what the merge itself brings.

    The staged tree is compared with `merge-tree --write-tree HEAD MERGE_HEAD`, so lines that
    came only from the merged branch are neither scope-checked nor hygiene-checked. Conflicted
    paths always count as changed.
    """
    proc = subprocess.run(
        ["git", "merge-tree", "--write-tree", "--name-only", "HEAD", "MERGE_HEAD"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if proc.returncode not in (0, 1):
        raise ValueError(f"git merge-tree failed: {proc.stderr.decode(errors='replace').strip()}")
    lines = proc.stdout.decode("utf-8", errors="replace").split("\n")
    merged = lines[0]
    conflicted = []
    for line in lines[1:]:
        if not line:
            break
        conflicted.append(line)
    try:
        staged = run_git(root, "write-tree").decode().strip()
    except ValueError as exc:
        raise ValueError(
            f"Unmerged path in worktree: resolve and stage every path ({exc})"
        ) from exc
    flags = ("--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--binary")
    changed = set(conflicted)
    patches: list[FilePatch] = []
    for entry in parse_status(
        run_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    ):
        xy, paths = entry
        if "U" in xy:
            raise ValueError(f"Unmerged path in worktree: {paths[0]}")
        if xy == "??":
            changed.update(paths)
            patch = untracked_patch(root, paths[0])
            if patch is not None:
                patches.append(patch)
    staged_patches = parse_patch(run_git(root, "diff", *flags, merged, staged), "staged")
    unstaged_patches = parse_patch(run_git(root, "diff", *flags), "unstaged")
    for patch in staged_patches + unstaged_patches:
        changed.add(patch.path)
    return changed, staged_patches + unstaged_patches + patches


def hygiene_findings(patches: list[FilePatch]) -> tuple[list[str], list[str]]:
    blocks: list[str] = []
    warns: list[str] = []
    for patch in patches:
        if not hygiene_target(patch.path):
            continue
        if patch.binary or patch.undecodable:
            blocks.append(
                f"{patch.path} ({patch.snapshot}): binary or unreadable TypeScript cannot be inspected"
            )
        for number, line in patch.added:
            if HYGIENE_PATTERN.search(line):
                blocks.append(
                    f"{patch.path}:{number} ({patch.snapshot}): forbidden TypeScript suppression or 'any'"
                )
        opened = sum(1 for _, line in patch.added if "/**" in line)
        dropped = sum(1 for line in patch.removed if "/**" in line)
        net = sum(1 for _, line in patch.added if DECLARATION.match(line)) - sum(
            1 for line in patch.removed if DECLARATION.match(line)
        )
        if dropped > opened and net >= 0:
            warns.append(
                f"{patch.path} ({patch.snapshot}): TSDoc comment may have been lost (heuristic)"
            )
    return list(dict.fromkeys(blocks)), list(dict.fromkeys(warns))


def check_scope(plan: Path, text: str, tid: str) -> tuple[str, list[str]]:
    likely, deny = scope_rules(text, tid)
    root = repository_root(plan.resolve().parent)
    if merge_in_progress(root):
        group = main_conflict_entries(text)
        if tid in group:
            likely = sorted(set(group.values()))
        changed, patches = inspect_merge(root)
    else:
        changed, patches = inspect_worktree(root)
    try:
        plan_rel = plan.resolve().relative_to(root).as_posix()
        sidecar_rel = (plan.resolve().parent / "history" / plan.name).relative_to(root).as_posix()
    except ValueError:
        plan_rel = sidecar_rel = ""
    blocks, warns = hygiene_findings(patches)
    for path in sorted(changed):
        denied = next((entry for entry in deny if path_matches(path, entry)), None)
        if denied is not None:
            blocks.append(f"{path}: matches Must not touch `{denied}`")
        elif path not in {plan_rel, sidecar_rel, PLAN_README} and not any(
            path_matches(path, entry) for entry in likely
        ):
            warns.append(f"{path}: outside Likely files")
    if blocks:
        raise ValueError("scope check failed:\n  - " + "\n  - ".join(blocks))
    return f"SCOPE OK: {tid} ({len(changed)} changed path(s), {len(warns)} warning(s))", warns


# ---------------------------------------------------------------------------
# Atomic completion
# ---------------------------------------------------------------------------

LOG_HEADER = "| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |"


def normalise_evidence(evidence: str | None) -> str:
    return normalise_required(evidence, "--evidence")


def normalise_required(evidence: str | None, flag: str) -> str:
    value = re.sub(r"\s*[\r\n]+\s*", " ", evidence or "").strip()
    if not value:
        raise ValueError(f"{flag} must not be empty")
    literal_evidence(flag, value)
    return value


def apply_completion(text: str, tid: str, when: str, identity: str, evidence: str) -> str:
    """Return the plan text with only the T/R progress, Updated header and one log row changed."""
    if tid.startswith("R"):
        start, end = section_span(text, "Review fixes")
        body, count = re.subn(
            rf"^(- )\[ \]( \*\*{re.escape(tid)}\*\* )",
            r"\1[x]\2",
            text[start:end],
            count=1,
            flags=re.MULTILINE,
        )
        if count != 1:
            raise ValueError(f"{tid} checkbox not found")
        text = text[:start] + body + text[end:]
    else:
        start, end = task_blocks(text)[tid]
        block = text[start:end]
        acceptance = re.search(
            r"^- \*\*Acceptance criteria:\*\*\s*\n(.*?)(?=^- \*\*|\Z)",
            block,
            re.MULTILINE | re.DOTALL,
        )
        if acceptance is None:
            raise ValueError(f"{tid} has no acceptance criteria")
        ticked = re.sub(r"^([ \t]*- )\[ \](?= )", r"\1[x]", acceptance.group(1), flags=re.MULTILINE)
        block = block[: acceptance.start(1)] + ticked + block[acceptance.end(1) :]
        block, count = re.subn(
            r"^- \*\*Progress:\*\*.*$",
            lambda _: f"- **Progress:** [x] Completed ({when})",
            block,
            count=1,
            flags=re.MULTILINE,
        )
        if count != 1:
            raise ValueError(f"{tid} Progress line not found")
        text = text[:start] + block + text[end:]
    text, count = re.subn(
        r"^(\*\*Status:\*\* \S+ \| \*\*Updated:\*\* )\S+$",
        lambda m: m.group(1) + when,
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError("Status/Updated header not found")
    return review_gate.append_table(
        text, "Implementation and verification log", LOG_HEADER, [when, tid, identity, evidence]
    )


def atomic_replace(path: Path, expected: bytes, new: bytes) -> None:
    """Replace path only if its bytes still equal expected; leaves the original intact on failure."""
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(new)
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copymode(path, temp)
        if path.read_bytes() != expected:
            raise ValueError("Plan changed while completing; aborting without writing")
        os.replace(temp, path)
    except BaseException as exc:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass
        if isinstance(exc, OSError):
            raise ValueError(f"Could not write plan: {exc}") from exc
        raise


VERIFY_ARGV = ["bun", "run", "verify"]
VERIFY_FAILURE_LINES = 120
VERIFY_SUCCESS_LINES = 3


def verification_path(root: Path, plan: Path, tid: str) -> Path:
    relative = checked_path(root, plan).relative_to(root).as_posix()
    key = hashlib.sha256(f"{relative}\0{tid}".encode("utf-8")).hexdigest()
    return checked_path(root, root / ".agent-workflow" / "verification" / f"{key}.json")


@dataclass(frozen=True)
class VerificationSnapshot:
    evidence: dict[str, str]
    files: dict[bytes, tuple[int, bytes, tuple[bytes, ...]]]


def snapshot_inputs(root: Path, plan: Path, *, named: bool = False) -> VerificationSnapshot:
    relative = checked_path(root, plan).relative_to(root).as_posix()
    scope = ("--", ".", ":(exclude).agent-workflow/")
    digest = hashlib.sha256()
    paths = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", *scope)
    index = run_git(root, "ls-files", "-z", "--stage", *scope)
    digest.update(index)
    staged: dict[bytes, list[bytes]] = {}
    for entry in index.split(b"\0")[:-1]:
        state, raw = entry.split(b"\t", 1)
        staged.setdefault(raw, []).append(state)
    files = {}
    for raw in sorted(set(paths.split(b"\0")) - {b""}):
        path = root / os.fsdecode(raw)
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            data = b""
            mode = 0
        else:
            if stat.S_ISLNK(mode):
                data = os.fsencode(os.readlink(path))
            elif stat.S_ISREG(mode):
                data = path.read_bytes()
            elif stat.S_ISDIR(mode):
                # Git's worktree diff also records submodule changes.
                data = b""
            else:
                raise ValueError(f"Cannot snapshot non-regular input: {path}")
        digest.update(raw + b"\0" + str(mode).encode() + b"\0")
        contents = hashlib.sha256(data).digest()
        digest.update(contents)
        files[raw] = (mode, contents, tuple(staged.get(raw, [])))
    digest.update(run_git(root, "diff", "--no-ext-diff", "--no-textconv", "--binary", *scope))
    inventory = root / "script-verification.json"
    if named and inventory.is_file():
        data = json.loads(inventory.read_text(encoding="utf-8"))
        lock = data.get("toolchain_lock") if isinstance(data, dict) else None
        if lock is not None:
            if not isinstance(lock, str) or not lock:
                raise ValueError("Invalid toolchain lock path")
            lock_path = checked_path(root, root / lock)
            if not lock_path.is_file():
                raise ValueError(f"Missing toolchain lock: {lock}")
            digest.update(
                b"toolchain-lock\0"
                + lock.encode()
                + b"\0"
                + hashlib.sha256(lock_path.read_bytes()).digest()
            )
    return VerificationSnapshot(
        {
            "head": run_git(root, "rev-parse", "HEAD").decode().strip(),
            "plan": relative,
            "fingerprint": review_gate.metadata(plan.read_text(encoding="utf-8"))["digest"],
            "inputs": digest.hexdigest(),
        },
        files,
    )


def load_verification(path: Path) -> dict:
    record = read_bytes(path)
    return json.loads(record) if record is not None else {}


def publish_verification(path: Path, record: dict) -> None:
    replace_record(path, read_bytes(path), json.dumps(record, sort_keys=True).encode("utf-8"))


def opted_in(text: str, tid: str) -> bool:
    blocks = task_blocks(text)
    if tid not in blocks:
        return False
    start, end = blocks[tid]
    return bool(re.search(r"^- \*\*Verification:\*\*\s*checks:", text[start:end], re.M))


def verify_task(plan: Path, tid: str) -> int:
    root = repository_root(plan.parent)
    record_path = verification_path(root, plan, tid)
    command = shlex.join(["bun", "run", "plans:task", str(plan), "--verify", tid])
    run_id = uuid.uuid4().hex
    with operation(root, command):
        manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
        if not manifest.get("scripts", {}).get("verify"):
            raise ValueError("No registered bun run verify script")
        status, tasks, text = read_plan(plan)
        preflight(status, tasks, tid, text)
        script_verification.preflight(
            root, text, tasks, task_blocks(text), target=tid, execution=True
        )
        named = opted_in(text, tid)
        run_dir = record_path.parent / record_path.stem / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        before = snapshot_inputs(root, plan, named=named)
        publish_verification(record_path, {"run": run_id, "state": "running", "item": tid})
    kwargs = {}
    if named:
        kwargs["env"] = {
            **os.environ,
            "AGENT_WORKFLOW_VERIFY_DIR": str(run_dir),
            "AGENT_WORKFLOW_VERIFY_RUN": run_id,
        }
    result = subprocess.run(
        VERIFY_ARGV, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kwargs
    )
    output = result.stdout or ""
    log_path = run_dir / "verify.log"
    log_path.write_text(output, encoding="utf-8")
    lines = output.splitlines()
    if result.returncode:
        print("\n".join(lines[-VERIFY_FAILURE_LINES:])[-16000:], file=sys.stderr)
        print(f"Full output: {log_path.relative_to(root).as_posix()}", file=sys.stderr)
    with operation(root, command):
        if load_verification(record_path).get("run") != run_id:
            if result.returncode:
                return result.returncode
            raise ValueError("A newer verification run superseded this result")
        after = snapshot_inputs(root, plan, named=named)
        step_error = None
        if named and result.returncode == 0:
            try:
                script_verification.validate_results(root, run_dir, run_id)
            except ValueError as exc:
                step_error = str(exc)
        evidence = {
            "run": run_id,
            "item": tid,
            "command": VERIFY_ARGV,
            "exit": result.returncode,
            "utc": review_gate.stamp(),
            "before": before.evidence,
            "after": after.evidence,
            "state": "passed"
            if result.returncode == 0 and before == after and not step_error
            else "invalid",
            "log": log_path.relative_to(root).as_posix(),
            "named": named,
        }
        publish_verification(record_path, evidence)
        # Keep the legacy path as a winner-only compatibility alias.
        record_path.with_suffix(".log").write_text(output, encoding="utf-8")
    if result.returncode:
        return result.returncode
    if step_error:
        raise ValueError(f"{step_error}; full output: {log_path.relative_to(root).as_posix()}")
    if before != after:
        changed = [
            repr(os.fsdecode(path))
            for path in sorted(before.files.keys() | after.files.keys())
            if before.files.get(path) != after.files.get(path)
        ]
        if not changed:
            labels = {
                "head": "HEAD",
                "plan": "plan path",
                "fingerprint": "plan fingerprint",
                "inputs": "Git worktree state",
            }
            changed = [
                label
                for key, label in labels.items()
                if before.evidence[key] != after.evidence[key]
            ]
        raise ValueError("Verification inputs changed while the command ran: " + ", ".join(changed))
    print(f"VERIFIED: {tid}")
    for line in [line for line in lines if line.strip()][-VERIFY_SUCCESS_LINES:]:
        print(f"  {line[-4000:]}")
    return 0


def verification_evidence(plan: Path, tid: str) -> str:
    root = repository_root(plan.parent)
    record = load_verification(verification_path(root, plan, tid))
    if (record.get("state"), record.get("item"), record.get("exit"), record.get("command")) != (
        "passed",
        tid,
        0,
        VERIFY_ARGV,
    ):
        raise ValueError(f"No successful recorded verification for {tid}")
    if (
        not record.get("before")
        == record.get("after")
        == snapshot_inputs(root, plan, named=bool(record.get("named"))).evidence
    ):
        raise ValueError(f"Recorded verification for {tid} is stale")
    counts = []
    if record.get("named"):
        run_id = record.get("run")
        if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
            raise ValueError("Invalid verification run identity")
        run_dir = (
            verification_path(root, plan, tid).parent
            / verification_path(root, plan, tid).stem
            / run_id
        )
        steps = script_verification.validate_results(root, run_dir, run_id)
        counts = [
            f"{step['id']}: {step['counts']['passed']} passed, {step['counts']['failed']} failed"
            for step in steps
            if "counts" in step
        ]
    detail = "; ".join(counts) if counts else "test counts unavailable"
    return f"Observed bun run verify exit 0 at {record['utc']} ({detail})."


def complete_item(
    plan: Path,
    tid: str,
    agent: str | None,
    model: str | None,
    evidence: str | None,
    *,
    use_verification: bool = False,
) -> str:
    command = shlex.join(["bun", "run", "plans:task", str(plan), "--complete", tid])
    with operation(plan_root(plan), command) as transaction:
        note = normalise_evidence(evidence)
        if opted_in(plan.read_text(encoding="utf-8"), tid) and not use_verification:
            raise ValueError("Opted-in task completion requires --use-verification")
        if use_verification:
            note = f"{verification_evidence(plan, tid)} {note}"
        return complete_locked(plan, tid, agent, model, note, transaction)


def complete_locked(
    plan: Path,
    tid: str,
    agent: str | None,
    model: str | None,
    evidence: str | None,
    transaction=None,
) -> str:
    product, model_name = review_gate.resolve_identity(agent, model)
    note = normalise_evidence(evidence)
    original = plan.read_bytes()
    if b"\r" in original:
        raise ValueError("Plan contains CR characters; normalise line endings before --complete")
    text, history = plan_history.combine(plan, original.decode("utf-8"))
    status, tasks, text = parse_plan_text(text, require_ready=True)
    preflight(status, tasks, tid, text)
    check_scope(plan, text, tid)
    when = review_gate.stamp()
    updated = apply_completion(text, tid, when, f"{product} ({model_name})", note)
    if (
        review_gate.stamp_algorithm(text, review_gate.metadata(text))(updated)
        != review_gate.metadata(text)["digest"]
    ):
        raise ValueError("Completion would change the approved fingerprint; aborting")
    new_status, new_tasks, _ = parse_plan_text(updated, require_ready=True)
    if tid.startswith("T") and not new_tasks[tid].done:
        raise ValueError(f"{tid} would not be complete after update; aborting")
    if history.inline:
        atomic_replace(plan, original, updated.encode("utf-8"))
    elif transaction is None:
        raise ValueError("Completing a plan with a history sidecar requires an operation")
    else:
        transaction.commit(plan_history.write_changes(plan, original, updated, history))
    return f"COMPLETED: {tid}"


def record_escalation(
    plan: Path,
    subject: str,
    reason: str,
    question: str,
    evidence: str,
    agent: str | None,
    model: str | None,
) -> str:
    reason = normalise_required(reason, "--reason")
    question = normalise_required(question, "--question")
    evidence = normalise_required(evidence, "--evidence")
    product, model_name = review_gate.resolve_identity(agent, model)
    entry = f"{reason} **Decision needed:** {question} **Evidence:** {evidence}"
    command = shlex.join(
        [
            "bun",
            "run",
            "plans:task",
            str(plan),
            "--escalate",
            subject,
            "--reason",
            reason,
            "--question",
            question,
            "--evidence",
            evidence,
            "--agent",
            product,
            "--model",
            model_name,
        ]
    )
    with operation(plan_root(plan), command) as transaction:
        original = plan.read_bytes()
        combined, history = plan_history.combine(plan, original.decode("utf-8"))
        status, tasks, text = parse_plan_text(combined, require_ready=True)
        start, end = section_span(text, "Escalations")
        records = list(ESCALATION_ITEM.finditer(text[start:end]))
        for record in records:
            if record[1] == " " and record[3] == subject and record[0].endswith(" " + entry):
                return f"NOOP: {subject} already has escalation {record[2]}"
        other_sections = text[:start] + text[end:]
        preflight(status, tasks, subject, other_sections)
        number = max((int(record[2][1:]) for record in records), default=0) + 1
        item_id = f"E{number}"
        existing = text[start:end].strip()
        body = existing + "\n" if existing and existing != "None." else ""
        body += f"- [ ] **{item_id} ({subject}):** {entry}"
        when = review_gate.stamp()
        updated = text[:start] + "\n\n" + body + "\n\n" + text[end:]
        updated = review_gate.substitute_metadata(updated)
        updated = review_gate.append_table(
            updated,
            "Implementation and verification log",
            LOG_HEADER,
            [when, subject, f"{product} ({model_name})", f"Escalated {item_id}. {entry}"],
        )
        parse_plan_text(updated, require_ready=True)
        if history.inline:
            atomic_replace(plan, original, updated.encode("utf-8"))
        else:
            transaction.commit(plan_history.write_changes(plan, original, updated, history))
        return f"ESCALATED: {item_id} ({subject})"


def mark_implemented(plan: Path, agent: str | None, model: str | None) -> str:
    argv = ["bun", "run", "plans:task", str(plan), "--mark-implemented"]
    for flag, value in (("--agent", agent), ("--model", model)):
        if value is not None:
            argv.extend((flag, value))
    with operation(plan_root(plan), shlex.join(argv)) as transaction:
        if transaction.recovered:
            return "IMPLEMENTED (recovered)"
        original = plan.read_bytes()
        combined, history = plan_history.combine(plan, original.decode("utf-8"))
        status, tasks, text = parse_plan_text(combined, require_ready=True)
        if status == "implemented":
            review_gate.check_current_index(plan, review_gate.metadata(text))
            return "NOOP: plan is already implemented"
        if status != "ready":
            raise ValueError("Marking implemented requires a ready plan")
        agent, model = review_gate.resolve_identity(agent, model)
        completion_gate(status, tasks, text)
        text = review_gate.substitute_metadata(text, status="implemented")
        text = review_gate.append_table(
            text,
            "Implementation and verification log",
            LOG_HEADER,
            [review_gate.stamp(), "Implement", f"{agent} ({model})", "Marked implemented"],
        )
        review_gate.save_transition(transaction, plan, original, text, history=history)
        return "IMPLEMENTED"


BRIEF_SECTIONS = (
    "Goal",
    "Scope",
    "Required reading",
    "Technical decisions",
    "Risks and open questions",
)


def brief_text(text: str, item: str) -> str:
    """Verbatim orientation sections plus the selected Tn block or Rn entry. Read-only."""
    requirements = brief_requirements(text)
    blocks = task_blocks(text)
    if requirements is not None and item in blocks:
        parts = []
        for name in ("Goal", "Scope"):
            start, end = section_span(text, name)
            parts.append(f"## {name}\n\n{text[start:end].strip()}")
        lines = [line for tasks, _, line in requirements.values() if item in tasks]
        parts.append("## Applicable requirements\n\n" + "\n".join(lines))
        try:
            start, end = section_span(text, "Escalations")
            relevant = {item}
            pending = [item]
            while pending:
                current = pending.pop()
                begin, finish = blocks[current]
                dependency = DEPENDS.search(text[begin:finish])
                for dep in re.findall(r"\bT[1-9]\d*\b", dependency.group(1) if dependency else ""):
                    if dep in blocks and dep not in relevant:
                        relevant.add(dep)
                        pending.append(dep)
            open_items = [
                match.group(0)
                for match in ESCALATION_ITEM.finditer(text, start, end)
                if match.group(1) == " "
                and (
                    match.group(3) in relevant
                    or "**Environment evidence:**" in match.group(0)
                    or "**Plan-wide:**" in match.group(0)
                )
            ]
            if open_items:
                parts.append("## Escalations\n\n" + "\n".join(open_items))
        except ValueError:
            pass
        start, end = blocks[item]
        parts.append(text[start:end].strip())
        return "\n\n".join(parts)
    parts = []
    for name in (*BRIEF_SECTIONS, "Escalations"):
        try:
            start, end = section_span(text, name)
        except ValueError:
            continue
        body = text[start:end].strip("\n")
        if name == "Escalations" and body.strip() in {"", "None."}:
            continue
        parts.append(f"## {name}\n\n{body}")
    if item in blocks:
        begin, finish = blocks[item]
        parts.append(text[begin:finish].strip("\n"))
        return "\n\n".join(parts)
    start, end = section_span(text, "Review fixes")
    matches = list(REVIEW_ITEM.finditer(text, start, end))
    for index, match in enumerate(matches):
        if match.group(2) == item:
            finish = matches[index + 1].start() if index + 1 < len(matches) else end
            parts.append(text[match.start() : finish].strip("\n"))
            return "\n\n".join(parts)
    raise ValueError(f"Unknown item {item}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="Markdown plan file")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--task", help="Specific task ID to check, e.g. T1")
    group.add_argument(
        "--check-complete", action="store_true", help="Check recorded plan completion"
    )
    group.add_argument("--mark-implemented", action="store_true")
    group.add_argument(
        "--verify", metavar="ID", help="Run the registered verification and record its result"
    )
    group.add_argument("--escalate", metavar="ID", help="Record a blocked task or review fix")
    group.add_argument(
        "--brief", metavar="ID", help="Print the orientation sections and the Tn or Rn item"
    )
    group.add_argument(
        "--preflight-verification",
        action="store_true",
        help="Validate opt-in verification declarations without running checks",
    )
    parser.add_argument("--reason")
    parser.add_argument("--question")
    parser.add_argument(
        "--check-scope",
        action="store_true",
        help="Check the uncommitted Git delta against --task Tn|Rn",
    )
    parser.add_argument(
        "--complete", metavar="ID", help="Atomically complete eligible task or review fix ID"
    )
    parser.add_argument(
        "--use-verification", action="store_true", help="Require current recorded verification"
    )
    parser.add_argument("--evidence", help="Acceptance evidence for --complete")
    parser.add_argument(
        "--agent", help="Default: $AGENT_NAME (--mark-implemented / --complete only)"
    )
    parser.add_argument(
        "--model", help="Default: $AGENT_MODEL (--mark-implemented / --complete only)"
    )
    args = parser.parse_args()
    if args.complete is not None and (
        args.task
        or args.check_scope
        or args.check_complete
        or args.mark_implemented
        or args.escalate is not None
        or args.verify is not None
    ):
        parser.error(
            "--complete is exclusive with --task, --check-scope, --check-complete and --mark-implemented"
        )
    if args.check_scope and not args.task:
        parser.error("--check-scope requires --task")
    if args.check_scope and (args.check_complete or args.mark_implemented):
        parser.error("--check-scope is exclusive with --check-complete and --mark-implemented")
    if args.evidence is not None and args.complete is None and args.escalate is None:
        parser.error("--evidence is only valid with --complete or --escalate")
    if args.complete is not None and args.evidence is None:
        parser.error("--complete requires --evidence")
    if args.escalate is None and (args.reason is not None or args.question is not None):
        parser.error("--reason and --question require --escalate")
    if args.use_verification and args.complete is None:
        parser.error("--use-verification requires --complete")
    try:
        review_gate.reject_reserved(args.plan)
        if args.preflight_verification:
            _, tasks, text = read_plan(args.plan, require_ready=False)
            for line in script_verification.preflight(
                plan_root(args.plan), text, tasks, task_blocks(text)
            ):
                print(line)
            return 0
        if args.brief is not None:
            assert_readable(plan_root(args.plan))
            text = review_gate.read(args.plan)
            output = brief_text(text, args.brief)
            if opted_in(text, args.brief):
                _, tasks, text = parse_plan_text(text, require_ready=False)
                obligations = script_verification.preflight(
                    plan_root(args.plan), text, tasks, task_blocks(text), target=args.brief
                )
                output += "\n\n## Verification obligations\n\n" + "\n".join(obligations)
            print(output)
            return 0
        if args.verify is not None:
            return verify_task(args.plan, args.verify)
        if args.escalate is not None:
            print(
                record_escalation(
                    args.plan,
                    args.escalate,
                    args.reason,
                    args.question,
                    args.evidence,
                    args.agent,
                    args.model,
                )
            )
            return 0
        if args.complete is not None:
            print(
                complete_item(
                    args.plan,
                    args.complete,
                    args.agent,
                    args.model,
                    args.evidence,
                    use_verification=args.use_verification,
                )
            )
            return 0
        if args.mark_implemented:
            print(mark_implemented(args.plan, args.agent, args.model))
            return 0
        status, tasks, text = read_plan(args.plan, require_ready=not args.check_complete)
        if args.check_scope:
            preflight(status, tasks, args.task, text)
            message, warnings = check_scope(args.plan, text, args.task)
            for warning in warnings:
                print(f"WARNING: {warning}", file=sys.stderr)
            print(message)
            return 0
        message = (
            completion_gate(status, tasks, text)
            if args.check_complete
            else preflight(status, tasks, args.task, text)
        )
        print(message)
        return 0
    except (ValueError, OSError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        remedy = getattr(exc, "remedy", None)
        if remedy is not None:
            actor, text = remedy
            print(f"REMEDY: {actor}: {text.replace('<plan>', str(args.plan))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
