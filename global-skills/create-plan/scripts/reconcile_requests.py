"""Reconcile tracked request bodies with independent plan closure."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess

from plan_operations import Change, checked_path, read_bytes
import plan_records as backlog
import request_records as records
import review_gate
from markdown_literals import inline_links
from plan_index import worktree_receipt


DECISION_SESSION = re.compile(r"^\*\*Decision session:\*\* (.+)$", re.MULTILINE)
DECLINE_REASON = re.compile(r"^\*\*(?:Decline reason|Reason):\*\* (.+)$", re.MULTILINE)


def git(root: Path, *argv: str, missing: bool = False) -> bytes | None:
    result = subprocess.run(["git", "--no-optional-locks", *argv], cwd=root, capture_output=True)
    if result.returncode:
        if missing and result.returncode in {1, 128}:
            return None
        raise ValueError(f"git {argv[0]}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def tracked(root: Path, *paths: str) -> list[Path]:
    files = git(root, "ls-files", "-z", "--", *paths)
    return [root / os.fsdecode(name) for name in files.split(b"\0") if name]


def read_text(root: Path, path: Path) -> str:
    data = read_bytes(checked_path(root, path))
    if data is None:
        raise ValueError(f"Missing request record: {path.relative_to(root)}")
    return data.decode("utf-8").replace("\r\n", "\n")


def receiver(root: Path) -> str:
    path = root / backlog.REQUESTS / "README.md"
    return (
        read_text(root, path) if path in tracked(root, str(backlog.REQUESTS / "README.md")) else ""
    )


def fields(pattern: re.Pattern, text: str) -> str | None:
    header = re.split(r"^## ", text, maxsplit=1, flags=re.MULTILINE)[0]
    matches = pattern.findall(header)
    if len(matches) > 1:
        raise ValueError("Repeated request decision field")
    return matches[0].strip().strip("`") if matches else None


def owner_slug(root: Path, path: Path, link: str) -> str:
    resolved = (
        root / link if link.startswith("specification/plans/") else path.parent / link
    ).resolve()
    active = root / "specification/plans"
    if (
        resolved.parent not in {active, active / "archive"}
        or resolved.suffix != ".md"
        or not records.SLUG.fullmatch(resolved.stem)
    ):
        raise ValueError(f"{path}: upstream owner is outside this repository's plans")
    return resolved.stem


def legacy_owners(root: Path, path: Path, text: str) -> list[str]:
    owners = []

    def collect(link, _):
        slug = owner_slug(root, path, link)
        if slug not in owners:
            owners.append(slug)
        return link

    records.transform_owner_fields(text, collect, path)
    return owners


def resolve_owner(root: Path, slug: str, closing: str | None) -> tuple[Path, bool]:
    folder = root / "specification/plans"
    active = checked_path(root, folder / f"{slug}.md")
    archived = checked_path(root, folder / "archive" / f"{slug}.md")
    if active.is_file() and archived.is_file():
        destination = worktree_receipt(active, active.read_bytes().decode("utf-8"))
        if destination == archived:
            active = archived
    if active != archived and active.is_file() == archived.is_file():
        raise ValueError(f"Missing or ambiguous request owner plan: {slug}")
    path = active if active.is_file() else archived
    text = read_text(root, path)
    if path == archived:
        if not review_gate.legacy_archive(text, path):
            if review_gate.metadata(text)["status"] != "archived":
                raise ValueError(f"Request owner is not an archived plan: {slug}")
            review_gate.check(text)
        return path, True
    if review_gate.metadata(text)["status"] == "archived":
        raise ValueError(f"Request owner is marked archived at its active path: {slug}")
    return (archived, True) if slug == closing else (active, False)


def retarget_owner(
    root: Path, source: Path, destination: Path, text: str, closing: str | None
) -> str:
    def replace_owner(link: str, markdown: bool) -> str:
        slug = owner_slug(root, source, link)
        target, _ = resolve_owner(root, slug, closing)
        return (
            os.path.relpath(target, destination.parent)
            if markdown
            else target.relative_to(root).as_posix()
        )

    return records.transform_owner_fields(text, replace_owner, source)


def local_target(root: Path, source: Path, link: str) -> tuple[Path, str] | None:
    if link.startswith(("#", "/")) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", link):
        return None
    value, fragment, anchor = link.partition("#")
    target = (source.parent / value).resolve()
    if not target.is_relative_to(root):
        return None
    return target, fragment + anchor


class OriginalMatch:
    def __init__(self, match, text: str):
        self.match = match
        self.text = text

    def __getitem__(self, group: int):
        start, end = self.match.span(group)
        return self.text[start:end] if start >= 0 else None

    def group(self, group: int = 0):
        return self[group]

    def start(self):
        return self.match.start()


def replace_links(text: str, transform) -> str:
    pieces = []
    cursor = 0
    for match in inline_links(text):
        pieces.extend((text[cursor : match.start()], transform(OriginalMatch(match, text))))
        cursor = match.end()
    pieces.append(text[cursor:])
    return "".join(pieces)


def preserve_request_links(
    root: Path, source: Path, destination: Path, text: str, pending: set[Path]
) -> None:
    def check_link(match):
        start = text.rfind("\n", 0, match.start()) + 1
        owner_field = (
            text.startswith("**Upstream plan:**", start)
            or records.STATUS.match(text, start)
            or records.VERIFICATION_OWNER.match(text, start)
        )
        if owner_field and re.fullmatch(records.PLAN_LOCATION, match[2]):
            return match[0]
        old = local_target(root, source, match[2])
        new = local_target(root, destination, match[2])
        if old != new:
            directory = root / backlog.REQUESTS
            if (
                old
                and new
                and old[0].parent == directory
                and new[0] == directory / "archive" / old[0].name
                and records.REQUEST_NAME.fullmatch(old[0].name)
            ):
                if new[0] in pending:
                    return match[0]
                if new[0].is_file() and old[0].is_file():
                    receipt_text = read_text(root, old[0])
                    if records.marker(receipt_text, records.RECEIPT_MARKER, 1, old[0]):
                        receipt = records.parse_receipt(old[0], receipt_text)
                        if receipt["location"] == "archived":
                            return match[0]
                raise ValueError(
                    f"{source}: reconcile the linked request {old[0].name} before moving this body"
                )
            raise ValueError(
                f"{source}: repair relative link {match[2]} and re-attest before archiving"
            )
        return match[0]

    replace_links(text, check_link)


def verify_evidence(root: Path, item: dict) -> None:
    for entry in item["evidence"]:
        path = entry.partition("#")[0]
        if ":" not in path:
            target = checked_path(root, root / path)
            if not target.is_file():
                raise ValueError(f"Missing delivered evidence for {item['item']}: {path}")
        else:
            ref, _, name = path.partition(":")
            repository, _, commit = ref.partition("@")
            manifest = root / "package.json"
            if manifest.is_file():
                package = records.parse_json(manifest.read_text()).get("name", "")
            else:
                package = root.name
            if package.rsplit("/", 1)[-1] == repository:
                if git(root, "cat-file", "-t", f"{commit}:{name}", missing=True) != b"blob\n":
                    raise ValueError(f"Missing cited Git evidence for {item['item']}: {entry}")


def verify_withdrawal(root: Path, item: dict) -> None:
    manifest = root / "package.json"
    package = (
        records.parse_json(manifest.read_text()).get("name", "")
        if manifest.is_file()
        else root.name
    )
    for entry in item["evidence"]:
        ref, name = entry.partition("#")[0].split(":", 1)
        repository, commit = ref.split("@", 1)
        if repository != package.rsplit("/", 1)[-1]:
            raise ValueError(f"Foreign withdrawal evidence: {entry}")
        resolved = git(root, "rev-parse", "--verify", f"{commit}^{{commit}}", missing=True)
        if (
            resolved is None
            or resolved.strip().decode() != commit
            or git(root, "merge-base", "--is-ancestor", commit, "HEAD", missing=True) is None
        ):
            raise ValueError(f"Unreachable withdrawal commit: {entry}")
        tree = git(root, "ls-tree", "-z", commit, "--", f":(literal){name}")
        match = re.fullmatch(rb"(100644|100755) blob ([0-9a-f]+)\t([^\x00]+)\x00", tree)
        if not match or os.fsdecode(match[3]) != name:
            raise ValueError(f"Missing or nonregular withdrawal evidence: {entry}")
        try:
            git(root, "cat-file", "blob", match[2].decode()).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"Withdrawal evidence is not UTF-8: {entry}") from exc


def protect_plan_links(
    root: Path,
    path: Path,
    before: str,
    after: str,
    *,
    legacy: bool = False,
    citation: str | None = None,
) -> None:
    if before == after:
        return
    relative = path.relative_to(root)
    guidance = (
        f"; protected citation {citation}; correct it through the owning record's workflow"
        if citation
        else ""
    )
    plans = Path("specification/plans")
    if relative.is_relative_to(plans / "archive"):
        raise ValueError(f"Archive would alter historical plan links in {relative}{guidance}")
    if relative.parent != plans or relative.name in {"README.md", "BACKLOG.md"}:
        return
    try:
        info = review_gate.metadata(before)
    except ValueError:
        if legacy:
            return  # The legacy archive command also accepts pre-gate plan headers.
        raise
    if info["status"] in {"ready", "implemented"}:
        fingerprint = (
            review_gate.fingerprint_legacy
            if info["version"] == 1
            else review_gate.fingerprint_v2_link_targets
        )
        if fingerprint(before) != fingerprint(after):
            raise ValueError(
                f"Archive would invalidate stamped links in {relative}; obtain an authorised revision{guidance}"
            )


def project_request_links(
    root: Path,
    changes: list[Change],
    moves: dict[Path, Path],
    *,
    closing: Path | None = None,
    closing_expected: str | None = None,
) -> list[Change]:
    """Resolve citations against the complete projected transaction before writing."""
    if not moves:
        return changes
    by_path = {change.path: change for change in changes}
    files = set(tracked(root, "*.md")) | set(by_path)
    request_root = root / backlog.REQUESTS
    for file in sorted(files):
        change = by_path.get(file)
        if change and change.after is None:
            continue
        if file.is_symlink() or file.resolve() != file or (not change and not file.is_file()):
            continue
        data = change.after if change else file.read_bytes()
        if data is None or file.suffix != ".md":
            continue
        before = data.decode("utf-8")

        citations = []

        def retarget(match):
            reference = local_target(root, file, match[2])
            if reference is None or reference[0] not in moves:
                return match[0]
            if file.is_relative_to(request_root):
                raise ValueError(
                    f"{file}: protected citation {match[2]} targets a removed request; correct it through the owning record's workflow"
                )
            citations.append(match[2])
            target = moves[reference[0]]
            if reference[1]:
                target = request_root / "archive" / reference[0].name
            return (
                match[1]
                + os.path.relpath(target, file.parent)
                + reference[1]
                + (match[3] or "")
                + match[4]
            )

        updated = replace_links(before, retarget)
        if updated != before:
            original_path = (
                closing if closing and file == closing.parent / "archive" / closing.name else file
            )
            original = original_path.read_bytes() if original_path.is_file() else data
            baseline = (
                closing_expected
                if closing_expected is not None and original_path == closing
                else original.decode("utf-8")
            )
            protect_plan_links(root, original_path, baseline, updated, citation=citations[0])
            by_path[file] = Change(
                file, change.before if change else original, updated.encode("utf-8")
            )
    return list(by_path.values())


def reconcile_changes(
    root: Path, *, closing: str | None = None, defer_links: bool = False
) -> list[Change]:
    directory = root / backlog.REQUESTS
    if not directory.is_dir():
        return []
    config = receiver(root)
    backlog_path = root / backlog.BACKLOG
    original_backlog = read_bytes(checked_path(root, backlog_path))
    items = backlog.parse_backlog(original_backlog)
    changes = []
    moves: dict[Path, Path] = {}
    body_moves: list[tuple[Path, Path, str]] = []
    dirty_backlog = False
    for path in sorted(set(tracked(root, str(backlog.REQUESTS)))):
        if path.parent != directory or path.name == "README.md" or path.suffix != ".md":
            continue
        records.checked_name(path)
        original = read_bytes(checked_path(root, path))
        if original is None:
            receipt_path = directory / "receipts" / path.name
            receipt_data = read_bytes(checked_path(root, receipt_path))
            archived = read_bytes(checked_path(root, directory / "archive" / path.name))
            if (
                receipt_data is not None
                and archived is not None
                and records.parse_receipt(receipt_path, receipt_data.decode("utf-8"))["location"]
                == "archived"
            ):
                continue  # A verified completed operation may still be unstaged.
            raise ValueError(f"Tracked request is missing: {path}")
        text = original.decode("utf-8").replace("\r\n", "\n")
        if records.marker(text, records.RECEIPT_MARKER, 1, path):
            receipt = records.parse_receipt(path, text)
            if not checked_path(root, path.parent / receipt["body"]).is_file():
                raise ValueError(f"Archived request receipt points to a missing body: {path}")
            continue
        state = records.request_status(text)
        version = records.body_version(text, config, path)
        if state == "open":
            continue
        available = records.DISPOSITIONS.search(text) is not None
        inventory = records.read_inventory(text)[1] if available else None
        old_owners = legacy_owners(root, path, text)
        owners = inventory.get("owners", []) if inventory else old_owners
        records.validate_owners(owners, root, allow_empty=state == "declined")
        if not set(old_owners).issubset(owners):
            raise ValueError(
                f"{path}: upstream plan references are missing from the disposition owners"
            )
        if closing is not None and closing not in owners:
            continue
        destinations = [resolve_owner(root, owner, closing) for owner in owners]
        if not all(archived for _, archived in destinations):
            if closing is not None and closing in old_owners:
                if inventory and "attestation" in inventory:
                    try:
                        records.validate_inventory(text, path, version, root)
                    except ValueError as exc:
                        raise ValueError(f"{path.relative_to(root)}: {exc}") from exc
                updated = retarget_owner(root, path, path, text, closing).encode("utf-8")
                if updated != original:
                    changes.append(Change(path, original, updated))
            continue
        if not available:
            raise ValueError(
                f"{path.relative_to(root)}: final archival needs independently attested dispositions"
            )
        inventory = records.validate_inventory(text, path, version, root)
        if any(
            item["state"] not in {"delivered", "deferred", "withdrawn"}
            for item in inventory["items"]
        ):
            raise ValueError(
                f"{path.relative_to(root)}: final owner closure has unresolved request items"
            )
        decline_reason = fields(DECLINE_REASON, text) or ""
        if state == "declined" and any(item["state"] != "deferred" for item in inventory["items"]):
            raise ValueError(
                f"{path.relative_to(root)}: declined items must retain their deferral in the backlog"
            )
        for item in inventory["items"]:
            if item["state"] == "deferred":
                existing = items.get(item["key"])
                summary = existing.summary if existing else f"{item['passage']} ({item['reason']})"
                dirty_backlog |= backlog.merge_item(items, item["key"], summary, [item["source"]])
            elif item["state"] == "delivered":
                verify_evidence(root, item)
            else:
                verify_withdrawal(root, item)
        destination = directory / "archive" / path.name
        if read_bytes(checked_path(root, destination)) is not None:
            raise ValueError(
                f"Request archive destination already exists: {destination.relative_to(root)}"
            )
        receipt_path = directory / "receipts" / path.name if version == 2 else path
        previous = original if version == 1 else read_bytes(checked_path(root, receipt_path))
        session = fields(DECISION_SESSION, text)
        if version == 2:
            if previous is None:
                raise ValueError(f"{path.relative_to(root)}: missing first-decision v2 receipt")
            taken = records.parse_receipt(receipt_path, previous.decode("utf-8"))
            if (
                taken["location"] != "active"
                or taken["decision"] != state
                or taken["decision_session"] != session
            ):
                raise ValueError(
                    f"{path.relative_to(root)}: active receipt disagrees with decision record"
                )
            if state == "declined" and taken["reason"] != decline_reason:
                raise ValueError(
                    f"{path.relative_to(root)}: decline reason changed after the decision"
                )
        body_moves.append((path, destination, text))
        body = retarget_owner(root, path, destination, text, closing).encode("utf-8")
        changes.append(Change(destination, None, body))
        changes.append(
            Change(
                receipt_path,
                previous,
                records.receipt(
                    receipt_path, destination, state, session, "archived", decline_reason
                ),
            )
        )
        if version == 2:
            changes.append(Change(path, original, None))
            moves[path] = receipt_path

    pending = {destination for _, destination, _ in body_moves}
    for source, destination, text in body_moves:
        preserve_request_links(root, source, destination, text, pending)
    if dirty_backlog:
        backlog.refuse_frozen(original_backlog)
        changes.append(Change(backlog_path, original_backlog, backlog.render_backlog(items)))
    if not defer_links:
        changes = project_request_links(root, changes, moves)
    return changes


def active_path(root: Path, path: Path) -> Path:
    if path.parent != backlog.REQUESTS:
        raise ValueError("Expected a direct request path under specification/requests")
    records.checked_name(path)
    return checked_path(root, root / path)


def attest(root: Path, transaction, relative: Path, agent: str | None, model: str | None) -> str:
    path = active_path(root, relative)
    data = read_bytes(path)
    if data is None:
        raise ValueError(f"Request does not exist: {relative}")
    text = data.decode("utf-8")
    body, inventory = records.read_inventory(text)
    if records.request_status(body) == "open":
        raise ValueError(f"Record the request decision before attestation: {relative}")
    product, model_name = review_gate.resolve_identity(agent, model)
    if not {"owners", "items"}.issubset(inventory):
        raise ValueError("Request dispositions require owners and items")
    digest, records_digest = records.attestation_digests(body, inventory, path)
    inventory["attestation"] = {
        "complete": True,
        "reviewer": f"{product} ({model_name})",
        "utc": review_gate.stamp(),
        "body_sha256": digest,
        "inventory_sha256": records_digest,
    }
    block = (
        "## Request dispositions\n\n```json\n"
        + json.dumps(inventory, ensure_ascii=False, indent="\t")
        + "\n```\n\n"
    )
    updated = records.DISPOSITIONS.sub(lambda _: block, text.replace("\r\n", "\n"), count=1)
    if text.strip().endswith("```"):
        updated = updated.rstrip() + "\n"
    records.validate_inventory(
        updated, path, records.body_version(body, receiver(root), path), root
    )
    for item in inventory["items"]:
        if item["state"] == "withdrawn":
            verify_withdrawal(root, item)
    transaction.commit([Change(path, data, updated.encode("utf-8"))])
    return f"ATTESTED: {relative}"


def decided_in_history(root: Path, path: Path) -> bool:
    relative = path.relative_to(root).as_posix()
    history = git(root, "log", "--full-history", "--format=%H", "main", "HEAD", "--", relative)
    for line in history.splitlines():
        previous = git(root, "show", f"{line.decode()}:{relative}", missing=True)
        if previous is not None:
            text = previous.decode("utf-8")
            if (
                records.marker(text, records.RECEIPT_MARKER, 1, path)
                or records.request_status(text) != "open"
            ):
                return True
    return False


def removed_from_main(root: Path, path: Path) -> bool:
    relative = path.relative_to(root).as_posix()
    main = "refs/heads/main"
    return git(root, "cat-file", "-e", f"{main}:{relative}", missing=True) is None and bool(
        git(root, "log", "--full-history", "-1", "--format=%H", main, "--", relative)
    )


def decide(
    root: Path, transaction, relative: Path, decision: str, plan: Path | None, reason: str | None
) -> str:
    path = active_path(root, relative)
    branch = git(root, "symbolic-ref", "HEAD", missing=True)
    if branch is None:
        raise ValueError("A named session branch is required for a request decision")
    session = branch.decode().strip()
    if session == "refs/heads/main" or session.startswith("refs/heads/plan/"):
        raise ValueError("Record the decision in its own session branch")
    worktrees = git(root, "worktree", "list", "--porcelain", "-z").decode().split("\0\0")
    if "branch refs/heads/main" not in worktrees[0].split("\0"):
        raise ValueError("main must remain checked out in the primary worktree during intake")
    receipt_path = path.parent / "receipts" / path.name
    archive = path.parent / "archive" / path.name
    data = read_bytes(path)
    if data is None:
        raise ValueError(f"Prepare the open request in the session worktree: {relative}")
    body = data.decode("utf-8").replace("\r\n", "\n")
    if (
        read_bytes(checked_path(root, receipt_path)) is not None
        or read_bytes(checked_path(root, archive)) is not None
        or records.marker(body, records.RECEIPT_MARKER, 1, path)
        or records.request_status(body) != "open"
        or any(decided_in_history(root, candidate) for candidate in (path, receipt_path, archive))
    ):
        raise ValueError(f"A request decision already exists for {path.name}")
    if removed_from_main(root, path):
        raise ValueError(f"The request path for {path.name} has prior history on main")
    version = records.body_version(body, receiver(root), path)
    if plan is None or reason:
        if decision != "declined" or plan is not None or not reason or not reason.strip():
            raise ValueError("Use --plan for a planned request or --reason for a declined request")
    target = "—"
    if plan is not None:
        if (
            plan.parent != Path("specification/plans")
            or not records.SLUG.fullmatch(plan.stem)
            or decision != "planned"
        ):
            raise ValueError("Request decisions require a canonical active owner plan")
        plan_path = checked_path(root, root / plan)
        review_gate.metadata(review_gate.read(plan_path))
        target = f"[{plan.stem}]({os.path.relpath(plan_path, path.parent)})"
    body = records.STATUS.sub(lambda _: f"**Status:** {decision}", body, count=1)
    owner = records.upstream_value(body)
    attributes = [f"**Decision session:** `{session}`"]
    if reason:
        reason = " ".join(reason.split())
        attributes.append(f"**Decline reason:** {reason}")
    if owner is not None:
        body = records.OWNER_LINE.sub(
            lambda _: "\n".join([f"**Upstream plan:** {target}", *attributes]), body, count=1
        )
    else:
        end = re.search(r"^## ", body, re.MULTILINE)
        position = end.start() if end else len(body)
        body = (
            body[:position].rstrip()
            + "\n"
            + "\n".join([f"**Upstream plan:** {target}", *attributes])
            + "\n\n"
            + body[position:]
        )
    changes = [Change(path, data, body.encode("utf-8"))]
    if version == 2:
        changes.append(
            Change(
                receipt_path,
                None,
                records.receipt(receipt_path, path, decision, session, "active", reason or ""),
            )
        )
    transaction.commit(changes)
    return f"DECIDED: {relative} ({decision})"
