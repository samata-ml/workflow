#!/usr/bin/env python3
"""Verify closure, commit history and safely archive workflow plans."""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "verify-plan" / "scripts"))
sys.path.insert(0, str(ROOT / "implement" / "scripts"))
sys.path.insert(0, str(ROOT / "create-plan" / "scripts"))
import plan_history
import review_gate
import task_gate
import fix_provenance
from git_land import conflicted_paths, main_conflict_rid, pr_lane, read_integrations
from markdown_literals import literal_mask, relative_target
from reconcile_requests import (
    protect_plan_links,
    reconcile_changes,
    project_request_links,
    replace_links,
)
from plan_index import index_path, rewrite, parse as parse_index, require_row, receipt_destination
from plan_operations import Change, assert_readable, operation, plan_root, read_bytes


def sub_links(replace, content):
    """Apply link substitutions outside fenced and inline code."""
    return replace_links(content, replace)


def git(*args):
    result = subprocess.run(
        ["git", *args], cwd=Path.cwd(), check=False, capture_output=True, text=True
    )
    if result.returncode:
        raise ValueError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def conflict_merge_entries(text, slug, main):
    """Completed main-conflict entries that a reviewed main-conflict merge in HEAD resolves.

    Such a merge is the commit of its whole group: a two-parent `{slug} R<n>:` commit naming a
    main-conflict entry (the subject that `git_land.r_merge_kept` recognises), whose second
    parent is on MAIN, counts for each completed main-conflict entry whose path conflicted
    between its parents. Entries may be completed in the merge or in a later commit.
    """
    entries = task_gate.main_conflict_entries(text)
    done = {rid for rid, (checked, _) in task_gate.review_items(text).items() if checked}
    entries = {rid: path for rid, path in entries.items() if rid in done}
    resolved = set()
    if not entries:
        return resolved
    for line in git("log", "--merges", "--format=%H %P%x00%s", "HEAD").splitlines():
        commits, subject = line.split("\0", 1)
        commit, *parents = commits.split()
        if (
            len(parents) != 2
            or main_conflict_rid(slug, subject, entries) is None
            or not fix_provenance.ancestor(parents[1], main)
        ):
            continue
        merged = subprocess.run(
            ["git", "merge-tree", "--write-tree", "--name-only", *parents],
            cwd=Path.cwd(),
            check=False,
            capture_output=True,
            text=True,
        )
        if merged.returncode not in (0, 1):
            raise ValueError(f"git merge-tree {commit[:12]}: {merged.stderr.strip()}")
        _, paths = conflicted_paths(merged) if merged.returncode == 1 else ("", [])
        resolved.update(
            rid
            for rid, entry in entries.items()
            if any(task_gate.path_matches(path, entry) for path in paths)
        )
    return resolved


@fix_provenance.original_history()
def commit_errors(path, base="main", *, allow_empty=False):
    slug = path.stem
    errors = []
    try:
        base_revision = (
            fix_provenance.literal_main() if base in {"main", "refs/heads/main"} else base
        )
        commits = git(
            "log", "--no-merges", "--format=%H%x00%s", f"{base_revision}..HEAD"
        ).splitlines()
        subjects = [line.split("\0", 1)[1] for line in commits]
        if not subjects and not allow_empty:
            errors.append("No commits since base")
        pattern = fix_provenance.subject_pattern(slug)
        authorised = fix_provenance.check_subject_exceptions(path, base)
        for line in commits:
            commit, subject = line.split("\0", 1)
            if not pattern.match(subject) and commit not in authorised:
                errors.append(f"Invalid commit subject: {subject}")
        text = review_gate.read(path)
        ids = set(
            re.findall(
                r"^### (T[1-9]\d*)\s+[—-]",
                review_gate.sections(text).get("Implementation tasks", ""),
                re.M,
            )
        )
        ids.update(task_gate.review_items(text))
        # Task commits may already be on the base branch (an earlier partial
        # integration before the plan was reopened), so search all of HEAD's history.
        history = git("log", "--no-merges", "--format=%s", "HEAD").splitlines()
        resolved = conflict_merge_entries(text, slug, base_revision)
        for tid in sorted(ids):
            if tid in resolved:
                continue
            if not any(re.match(rf"^{re.escape(slug)} {tid}: \S", subject) for subject in history):
                errors.append(f"Missing commit for {tid}")
    except (ValueError, OSError) as exc:
        errors.append(str(exc))
    return errors


def on_plan_branch(slug, base="main"):
    """Accept plan/<slug> itself or a session branch built on its tip (landed later with git_land.py)."""
    plan = f"refs/heads/plan/{slug}"
    try:
        branch = git("symbolic-ref", "--quiet", "HEAD").strip()
        plan_tip = fix_provenance.branch_oid(plan)
    except ValueError:
        return False
    if branch == plan:
        return True
    if branch in (fix_provenance.MAIN_REF, base, f"refs/heads/{base}") or branch.startswith(
        "refs/heads/plan/"
    ):
        return False
    return fix_provenance.ancestor(plan_tip, "HEAD")


@fix_provenance.original_history()
def integrated_snapshot(path, base, integrated):
    """Prove that a clean main-based session owns the recorded, already integrated plan."""
    plan_tip, landed_tip = map(fix_provenance.oid, integrated)
    if base != "main":
        raise ValueError("Integrated closure requires --base main")
    root = plan_root(path)
    absolute_plan = path.absolute()
    if absolute_plan.parent != root / "specification" / "plans":
        raise ValueError("Integrated closure requires a canonical active plan path")
    branch = git("symbolic-ref", "--quiet", "HEAD").strip()
    if branch == fix_provenance.MAIN_REF or branch.startswith("refs/heads/plan/"):
        raise ValueError("Integrated closure requires a separate session branch")
    head = git("rev-parse", "HEAD").strip()
    main = fix_provenance.literal_main()
    if fix_provenance.branch_oid(f"refs/heads/plan/{path.stem}") != plan_tip:
        raise ValueError("Integrated closure plan tip has changed")
    if not any(
        (record["slug"], record["plan_sha"], record["main_sha"])
        == (path.stem, plan_tip, landed_tip)
        for record in read_integrations(root)
    ):
        raise ValueError("No matching recorded plan integration")
    if not fix_provenance.ancestor(landed_tip, main) or not fix_provenance.ancestor(main, head):
        raise ValueError(
            "Integrated closure requires the recorded integration and current main in HEAD"
        )
    changed = git("diff", "--no-renames", "--name-only", "-z", f"{main}..{head}").split("\0")
    if git("rev-list", "--merges", f"{main}..{head}").strip() or any(
        name and not name.startswith("specification/") for name in changed
    ):
        raise ValueError("Integrated closure only accepts specification commits above main")
    if git("rev-list", "--merges", f"{landed_tip}..{plan_tip}").strip() or any(
        line.startswith("+ ") for line in git("cherry", landed_tip, plan_tip).splitlines()
    ):
        raise ValueError("Recorded integration does not contain every plan patch")
    sidecar = plan_history.sidecar_path(absolute_plan, review_gate.read(path))
    candidates = [absolute_plan] if sidecar is None else [absolute_plan, sidecar]
    for candidate in candidates:
        relative = candidate.relative_to(root).as_posix()
        blob = citing_entry(root, candidate, head)[1]
        if any(
            git("rev-parse", "--verify", f"{revision}:{relative}").strip() != blob
            for revision in (plan_tip, landed_tip, main)
        ):
            raise ValueError(f"{relative} has changed since the recorded integration")
    return head, main


def lane_refusal(path):
    """Refuse --integrated in the pull-request lane, where closure precedes the pull request."""
    if pr_lane(plan_root(path)):
        raise ValueError(
            "--integrated is for the private lane; in a pull-request repository close on "
            "plan/<slug> before the pull request"
        )


@fix_provenance.original_history()
def closure_errors(path, base="main", integrated=None):
    if integrated is not None:
        lane_refusal(path)
    errors = []
    try:
        text = review_gate.read(path)
        if review_gate.metadata(text)["status"] != "implemented":
            errors.append("Plan status must be implemented")
        try:
            status, tasks, _ = task_gate.read_plan(path, require_ready=True)
            task_gate.completion_gate(status, tasks, text)
        except ValueError as exc:
            errors.append(str(exc))
        sections = review_gate.sections(text)
        for name in ("Verification and definition of done", "Specification changes"):
            body = sections.get(name)
            if body is not None and re.search(r"^\s*[-*] \[ \]", body, re.M):
                errors.append(f"Unchecked item in {name}")
    except (ValueError, OSError) as exc:
        errors.append(str(exc))
    allow_empty = False
    try:
        if integrated is not None:
            integrated_snapshot(path, base, integrated)
            allow_empty = True
        elif not on_plan_branch(path.stem, base):
            errors.append("Wrong plan branch")
        if git("status", "--porcelain").strip():
            errors.append("Working tree is dirty")
    except ValueError as exc:
        errors.append(str(exc))
    try:
        review_gate.read(path)
        archive_changes(plan_root(path), path, path.read_bytes().decode("utf-8"))
    except (ValueError, OSError) as exc:
        errors.append(str(exc))
    errors.extend(commit_errors(path, base, allow_empty=allow_empty))
    return errors


def local_target(source, target):
    if not relative_target(target):
        return None
    path, _, fragment = target.partition("#")
    return (source.parent / path).resolve(), fragment


def heading_candidates(text):
    """Return live heading candidates and explicit anchor declarations in order."""
    mask = list(literal_mask(text))
    for comment in re.finditer(r"<!--[\s\S]*?(?:-->|\Z)", "".join(mask)):
        for pos in range(comment.start(), comment.end()):
            if text[pos] != "\n":
                mask[pos] = " "
    mask = "".join(mask).replace("\0", "\n")
    candidates = []
    tag = r"<[A-Za-z](?:[^>\"']|\"[^\"]*\"|'[^']*')*>"
    for match in re.finditer(tag, mask):
        if re.search(r"\s(?:id|name)\s*=", match.group(), re.I):
            candidates.append((match.start(), "anchor", text[match.start() : match.end()]))
    offset = 0
    previous = None
    for line in text.splitlines(keepends=True):
        visible = mask[offset : offset + len(line)].rstrip("\r\n")
        original = line.rstrip("\r\n")
        container = r"(?:[ \t]*(?:>[ \t]*|(?:[-+*]|\d+[.)])[ \t]+))*"
        if re.match(
            r"^" + container + r"[ \t]*<(?:[!?]|/?[A-Za-z][A-Za-z0-9-]*(?:[\s/>]|$))",
            visible,
        ):
            # A live HTML block can suppress Markdown headings until its end.
            # Refuse an unresolved context rather than treating its contents as headings.
            candidates.append((offset, "html", original))
        elif re.match(r"^" + container + r"[ \t]*#{1,6}(?:\s|$)", visible):
            candidates.append((offset, "heading", original))
        elif re.match(r"^" + container + r"[ \t]*(?:=+|-+)[ \t]*$", visible) and previous:
            candidates.append((offset, "setext", previous + "\n" + original))
        previous = original if visible.strip() else None
        offset += len(line)
    return [(kind, value) for _, kind, value in sorted(candidates)]


def prove_heading(text, fragment):
    """Prove a unique plain target and IDs of all preceding headings."""
    candidates = heading_candidates(text)

    class AnchorParser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.matches = False

        def handle_starttag(self, tag, attrs):
            self.matches |= any(
                name in ("id", "name") and value is not None and value.lower() == fragment.lower()
                for name, value in attrs
            )

    def matching_anchor(line):
        parser = AnchorParser()
        parser.feed(line)
        return parser.matches

    if any(kind == "anchor" and matching_anchor(line) for kind, line in candidates):
        raise ValueError("explicit anchor prevents heading proof")
    plain = re.compile(r"^#{1,6} +([A-Za-z0-9 ,\-–—]+?) *$")
    extended = re.compile(r"(?:[A-Za-z0-9 ,./\-–—]|(?<= )&(?= )|`[A-Za-z0-9_./-]+`)+")

    def slug(value):
        value = value.replace("`", "").strip().lower()
        return "".join(
            "-" if c == " " else c for c in value if c.isascii() and (c.isalnum() or c in " _-")
        )

    matches = [
        i
        for i, (kind, line) in enumerate(candidates)
        if kind == "heading" and (m := plain.fullmatch(line)) and slug(m[1]) == fragment
    ]
    if len(matches) != 1:
        raise ValueError("heading is missing or ambiguous")
    used = set()
    for kind, line in candidates[: matches[0] + 1]:
        opening = re.fullmatch(r"#{1,6} +(.+?) *", line) if kind == "heading" else None
        if not opening or not extended.fullmatch(opening[1]):
            raise ValueError("unsupported preceding heading")
        base = slug(opening[1])
        candidate = base
        suffix = 0
        while candidate in used:
            suffix += 1
            candidate = f"{base}-{suffix}"
        used.add(candidate)
    if candidate != fragment:
        raise ValueError("heading ID collision")
    return candidates


def archive(path, text):
    command = shlex.join(["bun", "run", "plans:close", "archive", str(path)])
    with operation(plan_root(path), command) as transaction:
        return archive_locked(transaction, path, text)


def archive_locked(transaction, path, text, *, legacy=False, sidecar_text=None, verify_pins=None):
    if transaction.recovered:
        return path.parent.absolute() / "archive" / path.name
    dependencies = {}
    destination, changes = archive_changes(
        transaction.root,
        path,
        text,
        legacy=legacy,
        sidecar_text=sidecar_text,
        dependencies=dependencies,
    )
    check_citing_snapshot(transaction.root, dependencies)
    if verify_pins is not None:
        verify_pins()
    transaction.commit(changes)
    return destination


def citing_entry(root, path, head):
    relative = path.relative_to(root).as_posix()
    tree = git("ls-tree", head, "--", relative).strip().split("\t", 1)
    index = git("ls-files", "--stage", "--", relative).strip().split("\t", 1)
    if len(tree) != 2 or tree[1] != relative or len(index) != 2 or index[1] != relative:
        raise ValueError(f"{path}: missing or unmerged HEAD/index entry")
    tree_fields, index_fields = tree[0].split(), index[0].split()
    if (
        len(tree_fields) != 3
        or len(index_fields) != 3
        or index_fields[2] != "0"
        or tree_fields[0] not in ("100644", "100755")
        or tree_fields[1] != "blob"
        or (tree_fields[0], tree_fields[2]) != tuple(index_fields[:2])
    ):
        raise ValueError(f"{path}: HEAD/index blob or regular-file mode mismatch")
    result = subprocess.run(
        ["git", "show", f"{head}:{relative}"], cwd=root, capture_output=True, check=False
    )
    worktree_mode = path.lstat().st_mode
    if (
        not stat.S_ISREG(worktree_mode)
        or ("100755" if worktree_mode & stat.S_IXUSR else "100644") != tree_fields[0]
    ):
        raise ValueError(f"{path}: worktree regular-file mode mismatch with HEAD and index")
    if result.returncode or read_bytes(path) != result.stdout:
        raise ValueError(f"{path}: worktree does not match HEAD and index")
    return (tree_fields[0], tree_fields[2])


def check_citing_snapshot(root, dependencies):
    if not dependencies:
        return
    head = dependencies["head"]
    if git("rev-parse", "HEAD").strip() != head:
        raise ValueError("HEAD changed during protected citation proof")
    for path, entry in dependencies["entries"].items():
        if citing_entry(root, path, head) != entry:
            raise ValueError(f"{path}: HEAD/index changed during protected citation proof")


def archive_changes(root, path, text, *, legacy=False, sidecar_text=None, dependencies=None):
    path = path.absolute()
    destination = path.parent / "archive" / path.name
    if destination.exists():
        raise ValueError(f"Archive already exists: {destination}")
    original_plan = path.read_bytes()
    original_text = original_plan.decode("utf-8")
    sidecar_old = None if legacy else plan_history.sidecar_path(path, original_text)
    original_sidecar = sidecar_new = None
    if sidecar_old is not None:
        original_sidecar = read_bytes(sidecar_old)
        if original_sidecar is None:
            raise ValueError(f"Plan history sidecar is missing: {sidecar_old}")
        sidecar_new = destination.parent / "history" / path.name
        if sidecar_new.exists():
            raise ValueError(f"Archive history already exists: {sidecar_new}")
        if sidecar_text is None:
            sidecar_text = original_sidecar.decode("utf-8")
    files = [
        Path(p).absolute()
        for p in git("ls-files", "-co", "--exclude-standard", "--", "*.md").splitlines()
    ]
    index = index_path(path)
    request_root = root / "specification" / "requests"
    files = [
        p
        for p in dict.fromkeys(files)
        if p not in (path, index, sidecar_old)
        and not p.is_relative_to(request_root)
        and not {"vendor", "node_modules"}.intersection(p.parts)
        and p.is_file()
        and p.resolve() == p
    ]
    if not legacy:
        review_gate.check(
            plan_history.combine(path, original_text, sidecar_text=None)[0], require_ready=True
        )
        if review_gate.metadata(original_text)["status"] != "implemented":
            raise ValueError("Plan status must be implemented")
    changes = []
    targets = []
    needs_receipt = False
    allowed_spans = {}
    excepted = set()
    citing_histories = {}
    if dependencies is None:
        dependencies = {}

    def eligible(source, content, fragment):
        if legacy or source.parent != path.parent or source.is_symlink():
            raise ValueError("source is not an active plan")
        info = review_gate.metadata(content)
        history_path = plan_history.sidecar_path(source, content)
        history_bytes = None
        if history_path is not None:
            try:
                head = dependencies.setdefault("head", git("rev-parse", "HEAD").strip())
                entries = dependencies.setdefault("entries", {})
                for candidate in (source, history_path):
                    entries[candidate] = citing_entry(root, candidate, head)
                history_bytes = read_bytes(history_path)
                combined, history = plan_history.combine(
                    source, content, history_bytes.decode("utf-8")
                )
                errors = plan_history.sidecar_errors(source, content, history)
                if errors:
                    raise ValueError("; ".join(errors))
                citing_histories[source] = (history_path, history_bytes)
            except (ValueError, OSError, UnicodeError) as error:
                raise ValueError(
                    f"{source}: history check failed for {history_path}: {error}"
                ) from error
        else:
            combined = content
        review_gate.check(combined, require_ready=True)
        if (
            info["version"] != 2
            or review_gate.stamp_algorithm(content, info) is not review_gate.fingerprint
        ):
            raise ValueError("source lacks a neutral v2 approval")
        _, rows, _ = parse_index(index.read_text())
        require_row(rows, source.name, info["status"])
        relative = source.relative_to(root).as_posix()
        if git("show", f"HEAD:{relative}") != content or git("show", f":{relative}") != content:
            raise ValueError("source does not match HEAD and index")
        prove_heading(original_text, fragment)

    def transform(content, old_source, new_source, moving, *, record=True, evidence=()):
        def replace(match):
            nonlocal needs_receipt
            target = local_target(old_source, match.group(2))
            if target is None:
                return match.group(0)
            resolved, fragment = target
            if (
                moving
                and not resolved.exists()
                and any(start <= match.start() < end for start, end in evidence)
            ):
                # Recorded history cannot be amended: a link that already resolved
                # nowhere is quoted evidence, kept byte for byte and not projected.
                return match.group(0)
            points_to_active = resolved == path
            points_to_sidecar = sidecar_old is not None and resolved == sidecar_old
            if resolved == path:
                resolved = destination
            elif points_to_sidecar:
                resolved = sidecar_new
            if not moving and resolved not in (destination, sidecar_new):
                return match.group(0)
            relative = os.path.relpath(resolved, new_source.parent)
            new = relative + ("#" + fragment if "#" in match.group(2) else "")
            replacement = match.group(1) + new + (match.group(3) or "") + match.group(4)
            if not moving:
                candidate = content[: match.start()] + replacement + content[match.match.end() :]
                try:
                    protect_plan_links(root, old_source, content, candidate)
                except ValueError as error:
                    if not str(error).startswith(
                        (
                            "Archive would alter historical plan links",
                            "Archive would invalidate stamped links",
                        )
                    ):
                        raise
                    if points_to_sidecar:
                        raise ValueError(
                            f"{old_source}: protected citation {match.group(2)} points to the plan history sidecar, which moves with the plan; a receipt cannot forward it"
                        ) from error
                    if fragment:
                        try:
                            if not points_to_active:
                                raise ValueError("target is not the active plan")
                            eligible(old_source, content, fragment)
                        except (ValueError, OSError) as reason:
                            raise ValueError(
                                f"{old_source}: protected citation {match.group(2)} has fragment #{fragment}; a receipt cannot forward it ({reason})"
                            ) from error
                        excepted.add(old_source)
                        if record:
                            allowed_spans.setdefault(old_source, []).append(
                                (match.match.start(2), match.match.end(2), new)
                            )
                        return replacement
                    needs_receipt = True
                    return match.group(0)
            if record:
                targets.append((new_source, resolved, new, match.group(2)))
                if not moving:
                    allowed_spans.setdefault(old_source, []).append(
                        (match.match.start(2), match.match.end(2), new)
                    )
            return replacement

        return sub_links(replace, content)

    expected_moving = transform(
        original_text,
        path,
        destination,
        True,
        record=False,
        evidence=review_gate.history_ranges(original_text),
    )
    moved_text = transform(text, path, destination, True, evidence=review_gate.history_ranges(text))
    if legacy:
        protect_plan_links(root, path, original_text, moved_text, legacy=True)
    changes.append(Change(destination, None, moved_text.encode("utf-8")))
    changes.append(Change(path, original_plan, None))
    if sidecar_old is not None:
        moved_sidecar = transform(
            sidecar_text, sidecar_old, sidecar_new, True, evidence=[(0, len(sidecar_text))]
        )
        changes.append(Change(sidecar_new, None, moved_sidecar.encode("utf-8")))
        changes.append(Change(sidecar_old, original_sidecar, None))
    for file in files:
        original = file.read_bytes()
        before = original.decode("utf-8")
        content = transform(before, file, file, False)
        if content != before:
            if file not in excepted:
                protect_plan_links(root, file, before, content)
            changes.append(Change(file, original, content.encode("utf-8")))
    by_path = {change.path: change for change in changes}
    if not legacy:
        requests = reconcile_changes(root, closing=path.stem, defer_links=True)
        for change in requests:
            previous = by_path.get(change.path)
            if previous is not None:
                if (
                    change.before != previous.before
                    or change.after is None
                    or previous.after is None
                ):
                    raise ValueError(f"Conflicting request and plan archival edits: {change.path}")
                combined = transform(change.after.decode("utf-8"), change.path, change.path, False)
                protect_plan_links(root, change.path, change.before.decode("utf-8"), combined)
                change = Change(change.path, change.before, combined.encode("utf-8"))
            by_path[change.path] = change
    if index is not None:
        request_change = by_path.get(index)
        original_index = request_change.before if request_change else read_bytes(index)
        index_data = request_change.after if request_change else original_index
        if original_index is None or index_data is None:
            raise ValueError(f"Plan index is missing: {index}")
        before = {} if legacy else review_gate.metadata(original_plan.decode("utf-8"))
        result = rewrite(
            index_data.decode("utf-8"),
            path.name,
            before.get("status"),
            "archived",
            before.get("creator"),
            before.get("verifier"),
            destination=f"archive/{path.name}",
        )
        result = transform(result, index, index, False)
        by_path[index] = Change(index, original_index, result.encode("utf-8"))
    moves = {}
    if not legacy:
        moves = {
            change.path: request_root / "receipts" / change.path.name
            for change in requests
            if change.path.parent == request_root and change.after is None
        }
        by_path = {
            change.path: change
            for change in project_request_links(
                root, list(by_path.values()), moves, closing=path, closing_expected=expected_moving
            )
        }
        expected_sections = review_gate.sections(expected_moving)
        actual_sections = review_gate.sections(by_path[destination].after.decode("utf-8"))
        if expected_moving.splitlines()[0] != moved_text.splitlines()[0] or any(
            expected_sections.get(name) != actual_sections.get(name)
            for name in (*review_gate.NORMATIVE, "Required reading", "Specification changes")
        ):
            raise ValueError(f"{path}: archive projection changed protected plan wording")
        if excepted and heading_candidates(original_text) != heading_candidates(
            by_path[destination].after.decode("utf-8")
        ):
            raise ValueError(f"{path}: archive projection changed heading candidates")
        for source in excepted:
            reconstructed = source.read_text()
            for start, end, replacement in sorted(allowed_spans[source], reverse=True):
                reconstructed = reconstructed[:start] + replacement + reconstructed[end:]
            projected = by_path[source].after.decode("utf-8")
            if reconstructed != projected:
                raise ValueError(
                    f"{source}: archive projection changed bytes outside allowed paths"
                )
            if source in citing_histories:
                history_path, history_bytes = citing_histories[source]
                if history_path in by_path:
                    raise ValueError(
                        f"{history_path}: projected edit conflicts with protected history"
                    )
                combined, history = plan_history.combine(
                    source, projected, history_bytes.decode("utf-8")
                )
                errors = plan_history.sidecar_errors(source, projected, history)
                if errors:
                    raise ValueError(
                        f"{history_path}: projected history check failed: {'; '.join(errors)}"
                    )
                by_path[history_path] = Change(history_path, history_bytes, history_bytes)
            else:
                combined = projected
            review_gate.check(combined, require_ready=True)
    if needs_receipt:
        receipt = (
            f"<!-- plan-archive-receipt: 1 -->\n\n[Archived plan](archive/{path.name})\n".encode(
                "utf-8"
            )
        )
        by_path[path] = Change(path, original_plan, receipt)
        _, rows, _ = parse_index(by_path[index].after.decode("utf-8"))
        require_row(rows, f"archive/{path.name}", "archived")
        if review_gate.metadata(by_path[destination].after.decode("utf-8"))["status"] == "archived":

            def projected(candidate):
                change = by_path.get(candidate)
                data = change.after if change else read_bytes(candidate)
                return data.decode("utf-8") if data is not None else None

            receipt_destination(path, receipt.decode("utf-8"), projected)
    for source, resolved, target, original_target in targets:
        if resolved in moves:
            resolved = (
                (request_root / "archive" / resolved.name) if "#" in target else moves[resolved]
            )
        proposed = by_path.get(resolved)
        if resolved.is_relative_to(root) and (
            (proposed is not None and proposed.after is None)
            or (proposed is None and not resolved.exists())
        ):
            raise ValueError(
                f"{source}: unresolved link {original_target}; projected {target} resolves to {resolved}; correct it through the owning record's workflow"
            )
    return destination, list(by_path.values())


def archive_legacy(path):
    command = shlex.join(["bun", "run", "plans:close", "archive", str(path)])
    with operation(plan_root(path), command) as transaction:
        if transaction.recovered:
            return path.parent.absolute() / "archive" / path.name
        return archive_legacy_locked(transaction, path)


def archive_legacy_locked(transaction, path):
    review_gate.read(path)
    text = path.read_bytes().decode("utf-8")
    if not re.search(r"^\*\*Status:\*\*\s*implemented\b.*$", text, re.I | re.M):
        raise ValueError("Legacy archive requires implemented status")
    text = re.sub(
        r"^\*\*Status:\*\*\s*implemented\b.*$",
        f"**Status:** archived | **Updated:** {review_gate.stamp()}",
        text,
        count=1,
        flags=re.I | re.M,
    )
    return archive_locked(transaction, path, text, legacy=True)


@fix_provenance.original_history()
def close(path, agent, model, summary, base="main", integrated=None):
    if integrated is not None:
        lane_refusal(path)
    argv = ["bun", "run", "plans:close", "close", str(path), "--summary", summary]
    for flag, value in (("--agent", agent), ("--model", model), ("--base", base)):
        if value is not None:
            argv.extend((flag, value))
    if integrated is not None:
        argv.extend(("--integrated", *integrated))
    with operation(plan_root(path), shlex.join(argv)) as transaction:
        if transaction.recovered:
            return path.parent.absolute() / "archive" / path.name
        return close_locked(transaction, path, agent, model, summary, base, integrated)


@fix_provenance.original_history()
def close_locked(transaction, path, agent, model, summary, base, integrated=None):
    agent, model = review_gate.resolve_identity(agent, model)
    head = git("rev-parse", "--verify", "HEAD").strip()
    evidence_main = (
        fix_provenance.literal_main()
        if fix_provenance.has_subject_exceptions(head, path.stem)
        else None
    )
    snapshot = integrated_snapshot(path, base, integrated) if integrated is not None else None
    errors = closure_errors(path, base, integrated)
    if errors:
        raise ValueError("\n".join(errors))
    review_gate.read(path)
    text, history = plan_history.combine(path, path.read_bytes().decode("utf-8"))
    identity = f"{agent} ({model})"
    text = review_gate.substitute_metadata(text, status="archived")
    text = re.sub(
        r"^\*\*Implementation verified by:\*\* .*\| \*\*Implementation verified:\*\* .*$",
        f"**Implementation verified by:** {identity} | **Implementation verified:** {review_gate.stamp()}",
        text,
        count=1,
        flags=re.M,
    )
    if integrated is not None:
        plan_tip, landed_tip = integrated
        summary += f" Recorded integration: {plan_tip} on main as {landed_tip}."
    text = review_gate.append_table(
        text,
        "Implementation and verification log",
        "| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |",
        [review_gate.stamp(), "Review", identity, f"Closed: {summary}"],
    )
    plan_text, updated = plan_history.split(path, text, history)

    def verify_head():
        if git("rev-parse", "--verify", "HEAD").strip() != head:
            raise ValueError("Git HEAD changed during closure")

    def verify_pins():
        verify_head()
        if integrated is not None and integrated_snapshot(path, base, integrated) != snapshot:
            raise ValueError("Git refs changed during integrated closure")
        if evidence_main is not None:
            if fix_provenance.literal_main() != evidence_main:
                raise ValueError("Git refs changed during subject exception closure")
            fix_provenance.check_subject_exceptions(path, base)
            if fix_provenance.literal_main() != evidence_main:
                raise ValueError("Git refs changed during subject exception closure")
        verify_head()

    return archive_locked(
        transaction,
        path,
        plan_text,
        sidecar_text=None if updated.inline else updated.text,
        verify_pins=verify_pins,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "commits", "close", "archive"):
        sub = subs.add_parser(name)
        sub.add_argument("plan", type=Path)
        if name != "archive":
            sub.add_argument("--base", default="main")
        if name in {"check", "close"}:
            sub.add_argument(
                "--integrated",
                nargs=2,
                metavar=("PLAN_TIP", "LANDED_TIP"),
                help="close a plan already on main using the exact recorded integration pins",
            )
        if name == "close":
            sub.add_argument("--agent", help="Default: $AGENT_NAME")
            sub.add_argument("--model", help="Default: $AGENT_MODEL")
            sub.add_argument("--summary", required=True)
    authorised = subs.add_parser(
        "authorize-fix", help="Maintainer-only: record an exact authorised fix"
    )
    authorised.add_argument("plan", type=Path)
    authorised.add_argument("--commit", required=True)
    authorised.add_argument("--expect-main", required=True)
    authorised.add_argument("--expect-plan-hash", required=True)
    authorised.add_argument("--maintainer", required=True)
    authorised.add_argument("--fix-session", required=True)
    authorised.add_argument("--reason", required=True)
    authorised.add_argument("--criterion", required=True)
    authorised.add_argument("--supersede", action="append", default=[])
    disposition = subs.add_parser(
        "record-fix-disposition", help="Maintainer-only: record a rejected fix and its replacement"
    )
    disposition.add_argument("plan", type=Path)
    for flag in (
        "commit",
        "replacement",
        "expect-main",
        "expect-plan-hash",
        "maintainer",
        "reason",
        "failed-review",
    ):
        disposition.add_argument(f"--{flag}", required=True)
    disposition.add_argument("--supersede", action="append", default=[])
    prerequisite = subs.add_parser(
        "record-verification-prerequisite",
        help="Maintainer-only: record a separately approved verification prerequisite",
    )
    prerequisite.add_argument("plan", type=Path)
    for flag in (
        "commit",
        "expect-main",
        "expect-plan-hash",
        "maintainer",
        "prerequisite-session",
        "escalation",
        "approval-commit",
        "reason",
    ):
        prerequisite.add_argument(f"--{flag}", required=True)
    prerequisite.add_argument("--approval-line", type=int, required=True)
    prerequisite.add_argument("--supersede", action="append", default=[])
    prereq_attest = subs.add_parser(
        "attest-verification-prerequisite", help="Independently attest an approved prerequisite"
    )
    prereq_attest.add_argument("plan", type=Path)
    for flag in ("commit", "approval", "agent", "model", "session", "evidence"):
        prereq_attest.add_argument(f"--{flag}", required=True)
    prereq_attest.add_argument(
        "--command", dest="verification_commands", action="append", required=True
    )
    inherited = subs.add_parser(
        "record-inherited-commit", help="Maintainer-only: record inherited work"
    )
    inherited.add_argument("plan", type=Path)
    for flag in (
        "commit",
        "expect-main",
        "expect-plan-hash",
        "maintainer",
        "category",
        "owner",
        "source-commit",
        "source-path",
        "reason",
    ):
        inherited.add_argument(f"--{flag}", required=True)
    inherited.add_argument("--source-line", type=int, required=True)
    inherited.add_argument("--contributor", action="append", required=True)
    inherited.add_argument("--contributor-session", action="append", default=[])
    inherited.add_argument("--supersede", action="append", default=[])
    inherited_attest = subs.add_parser(
        "attest-inherited-commit", help="Independently attest inherited work"
    )
    inherited_attest.add_argument("plan", type=Path)
    for flag in ("commit", "approval", "agent", "model", "session", "independence", "evidence"):
        inherited_attest.add_argument(f"--{flag}", required=True)
    inherited_attest.add_argument(
        "--command", dest="verification_commands", action="append", required=True
    )
    subject = subs.add_parser(
        "record-subject-exception", help="Maintainer-only: record an exact subject exception"
    )
    subject.add_argument("plan", type=Path)
    for flag in ("commit", "expect-main", "expect-plan-hash", "maintainer", "reason"):
        subject.add_argument(f"--{flag}", required=True)
    subject.add_argument("--scope", action="append", required=True, metavar="CRITERION=PATH")
    subject.add_argument("--contributor", action="append", required=True)
    subject.add_argument("--contributor-session", action="append", default=[])
    subject.add_argument("--supersede", action="append", default=[])
    subject_attest = subs.add_parser(
        "attest-subject-exception", help="Independently attest an exact subject exception"
    )
    subject_attest.add_argument("plan", type=Path)
    for flag in (
        "commit",
        "approval",
        "expect-checked-head",
        "agent",
        "model",
        "session",
        "independence",
        "scope-evidence",
        "evidence",
    ):
        subject_attest.add_argument(f"--{flag}", required=True)
    subject_attest.add_argument(
        "--command", dest="verification_commands", action="append", required=True
    )
    attested = subs.add_parser("attest-fix", help="Independently attest a committed authorisation")
    attested.add_argument("plan", type=Path)
    attested.add_argument("--commit", required=True)
    attested.add_argument("--authorisation", required=True)
    attested.add_argument("--agent", required=True)
    attested.add_argument("--model", required=True)
    attested.add_argument("--session", required=True)
    args = parser.parse_args()
    try:
        review_gate.reject_reserved(args.plan)
        if args.command == "record-subject-exception":
            path = fix_provenance.record_subject_exception(
                args.plan,
                args.commit,
                args.expect_main,
                args.expect_plan_hash,
                args.maintainer,
                args.scope,
                args.contributor,
                args.contributor_session,
                args.reason,
                args.supersede,
            )
            print(f"RECORDED: {path}")
        elif args.command == "attest-subject-exception":
            path = fix_provenance.attest_subject_exception(
                args.plan,
                args.commit,
                args.approval,
                args.expect_checked_head,
                args.agent,
                args.model,
                args.session,
                args.independence,
                args.scope_evidence,
                args.verification_commands,
                args.evidence,
            )
            print(f"ATTESTED: {path}")
        elif args.command == "record-inherited-commit":
            print(
                f"RECORDED: {fix_provenance.record_inherited(args.plan, args.commit, args.expect_main, args.expect_plan_hash, args.maintainer, args.category, args.owner, args.source_commit, args.source_path, args.source_line, args.contributor, args.contributor_session, args.reason, args.supersede)}"
            )
        elif args.command == "attest-inherited-commit":
            print(
                f"ATTESTED: {fix_provenance.attest_inherited(args.plan, args.commit, args.approval, args.agent, args.model, args.session, args.independence, args.verification_commands, args.evidence)}"
            )
        elif args.command == "authorize-fix":
            print(
                f"RECORDED: {fix_provenance.authorise(args.plan, args.commit, args.expect_main, args.expect_plan_hash, args.maintainer, args.fix_session, args.reason, args.criterion, args.supersede)}"
            )
        elif args.command == "record-fix-disposition":
            print(
                f"RECORDED: {fix_provenance.record_disposition(args.plan, args.commit, args.replacement, args.expect_main, args.expect_plan_hash, args.maintainer, args.reason, args.failed_review, args.supersede)}"
            )
        elif args.command == "record-verification-prerequisite":
            print(
                f"RECORDED: {fix_provenance.record_prerequisite(args.plan, args.commit, args.expect_main, args.expect_plan_hash, args.maintainer, args.prerequisite_session, args.escalation, args.approval_commit, args.approval_line, args.reason, args.supersede)}"
            )
        elif args.command == "attest-verification-prerequisite":
            print(
                f"ATTESTED: {fix_provenance.attest_prerequisite(args.plan, args.commit, args.approval, args.agent, args.model, args.session, args.verification_commands, args.evidence)}"
            )
        elif args.command == "attest-fix":
            print(
                f"ATTESTED: {fix_provenance.attest(args.plan, args.commit, args.authorisation, args.agent, args.model, args.session)}"
            )
        elif args.command in {"check", "commits"}:
            assert_readable(plan_root(args.plan))
            errors = (
                closure_errors(args.plan, args.base, args.integrated)
                if args.command == "check"
                else commit_errors(args.plan, args.base)
            )
            if errors:
                raise ValueError("\n".join(errors))
            print("PASS")
        elif args.command == "archive":
            print(f"ARCHIVED: {archive_legacy(args.plan)}")
        else:
            destination = close(
                args.plan, args.agent, args.model, args.summary, args.base, args.integrated
            )
            print(f"ARCHIVED: {destination}")
            if pr_lane(plan_root(args.plan)):
                print(
                    f"Commit {args.plan.stem} closure: {args.summary}; land on plan/{args.plan.stem}, "
                    f"then hand the maintainer plan/{args.plan.stem} at its head to push and open a pull request."
                )
            else:
                print(
                    f"Commit {args.plan.stem} closure: {args.summary}; ask the maintainer to approve integration."
                )
        return 0
    except (ValueError, OSError, UnicodeError) as exc:
        if args.command in {"record-subject-exception", "attest-subject-exception"}:
            actor = "maintainer" if args.command == "record-subject-exception" else "verifier"
            print(
                f"BLOCKED: Subject exception {args.commit}: {exc}; {actor} must act",
                file=sys.stderr,
            )
            return 1
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
