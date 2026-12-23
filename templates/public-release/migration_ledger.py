#!/usr/bin/env python3
"""Check a private migration ledger and plan its public issue creation.

The ledger is a JSON file the maintainer keeps in the legacy private repository. This tool is
standard library only and never touches the network. `check` validates every record, its public
text and its protected citations against source checkouts. `plan` prints, for each `issue` record,
whether to reuse an existing issue or create one.

Exit status: 0 clean, 1 on any validation error, 2 on a usage error or unreadable input.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
OWNER = re.compile(r"[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*")
CITATION = re.compile(r"(?P<repo>[^/\s:]+/[^/\s:]+):(?P<path>[^#\s]+)#(?P<anchor>\S+)")
COMMIT_CITATION = re.compile(
    r"(?<![\w./-])(?:[A-Za-z0-9][\w.-]*/)?[A-Za-z0-9][\w.-]*@[0-9a-fA-F]{7,40}(?![0-9a-fA-F])"
)
ABSOLUTE_PATH = re.compile(r"(?<![\w.:/<>~-])/(?:[\w.-]+/)+[\w.-]+")
HOME_PATH = re.compile(r"(?<![\w.-])~/")
ISSUE_URL = re.compile(r"https://github\.com/([^/\s]+)/([^/\s]+)/issues/(\d+)", re.IGNORECASE)
ANCHOR_ID = re.compile(r"<a\s+(?:id|name)=\"([^\"]+)\"", re.IGNORECASE)

KINDS = ("backlog", "action", "plan", "request", "list-item")
ALLOWED = {
    "backlog": {"issue", "withdrawn"},
    "action": {"issue", "private retention"},
    "plan": {"transferred", "private retention", "delivered", "withdrawn"},
    "request": {"issue", "delivered", "withdrawn", "deferred"},
    "list-item": {"issue", "discussion", "withdrawn"},
}
DISPOSITIONS = (
    "issue",
    "discussion",
    "private retention",
    "transferred",
    "delivered",
    "withdrawn",
    "deferred",
)
FIELDS = {
    "source_key",
    "owner",
    "kind",
    "disposition",
    "private",
    "key",
    "deferred_to",
    "public_title",
    "public_body",
    "url",
    "target",
    "private_sources",
    "protected",
}


class LedgerError(Exception):
    """The ledger cannot be read as a ledger at all."""


def load_ledger(path: Path) -> dict:
    try:
        ledger = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LedgerError(f"cannot read ledger {path}: {error}") from error
    if not isinstance(ledger, dict) or not isinstance(ledger.get("records"), list):
        raise LedgerError(f"ledger {path} must be an object with a records list")
    if not all(isinstance(record, dict) for record in ledger["records"]):
        raise LedgerError(f"ledger {path} records must all be objects")
    return ledger


def heading_slug(title: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", title.strip().lower())
    return re.sub(r"\s", "-", slug)


def anchors(text: str) -> set[str]:
    found = set(ANCHOR_ID.findall(text))
    for line in text.splitlines():
        heading = re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line)
        if heading:
            found.add(heading_slug(heading.group(1)))
    return found


def public_text_problems(text: str, private_repositories: list[str]) -> list[str]:
    problems = []
    if COMMIT_CITATION.search(text):
        problems.append("public text has a repo@sha citation")
    if ABSOLUTE_PATH.search(text) or HOME_PATH.search(text):
        problems.append("public text has an absolute or home path")
    for repository in private_repositories:
        link = re.compile(r"github\.com[/:]" + re.escape(repository) + r"(?![\w.-])", re.IGNORECASE)
        if link.search(text):
            problems.append(f"public text links to private repository {repository}")
    return problems


def citation_problems(citation: object, roots: dict[str, Path]) -> list[str]:
    if not isinstance(citation, str) or not (match := CITATION.fullmatch(citation)):
        return [f"unqualified protected citation {citation!r}: use <owner>/<repo>:<path>#<anchor>"]
    repository, relative, anchor = match["repo"], match["path"], match["anchor"]
    if repository not in roots:
        return [f"no checkout for {repository}"]
    root = roots[repository].resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        return [f"unresolved protected citation {citation}: no such file"]
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [f"unresolved protected citation {citation}: unreadable file"]
    if anchor not in anchors(text):
        return [f"unresolved protected citation {citation}: no such anchor"]
    return []


def record_problems(
    record: dict,
    by_source: dict[str, dict],
    private_repositories: list[str],
    roots: dict[str, Path],
) -> list[str]:
    problems = [f"unknown field {name}" for name in sorted(set(record) - FIELDS)]
    owner, kind = record.get("owner"), record.get("kind")
    disposition, private = record.get("disposition"), record.get("private")
    if not isinstance(owner, str) or not OWNER.fullmatch(owner):
        problems.append("owner must be <owner>/<repo>")
    if kind not in KINDS:
        problems.append(f"kind must be one of {', '.join(KINDS)}")
    if not isinstance(private, bool):
        problems.append("private must be a boolean")
    if disposition is None:
        problems.append("missing disposition")
    elif disposition not in DISPOSITIONS:
        problems.append(f"unknown disposition {disposition!r}")
    elif kind in ALLOWED and disposition not in ALLOWED[kind]:
        problems.append(f"disposition {disposition} is not valid for kind {kind}")
    if isinstance(private, bool):
        if private and disposition in ("issue", "discussion"):
            problems.append(f"a private record cannot take disposition {disposition}")
        if disposition == "private retention" and not private:
            problems.append("private retention requires private: true")

    for name in ("private_sources", "protected"):
        value = record.get(name, [])
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            problems.append(f"{name} must be a list of strings")
    sources = record.get("private_sources")
    if not isinstance(sources, list):
        sources = []

    public = disposition in ("issue", "discussion")
    url = record.get("url")
    if url is not None and (not isinstance(url, str) or not public):
        problems.append("url is for issue and discussion records only")
    if public:
        for name in ("public_title", "public_body"):
            if not isinstance(record.get(name), str) or not record[name].strip():
                problems.append(f"{name} is required for {disposition}")
        for name in ("public_title", "public_body"):
            if isinstance(record.get(name), str):
                problems += public_text_problems(record[name], private_repositories)

    key = record.get("key")
    if disposition == "issue":
        if not isinstance(key, str) or not KEY.fullmatch(key):
            problems.append("an issue record needs a key matching [a-z0-9]+(-[a-z0-9]+)*")
        else:
            body = record.get("public_body")
            lines = body.splitlines() if isinstance(body, str) else []
            if f"Key: {key}" not in lines:
                problems.append(f"issue body lacks its Key: {key} line")
    elif "key" in record:
        problems.append("key is for issue records only")

    if kind == "request" and disposition in ("delivered", "withdrawn", "deferred"):
        if not sources:
            problems.append(f"a {disposition} request needs a private_sources citation")
    if kind == "request" and disposition == "deferred":
        deferred_to = record.get("deferred_to")
        target = by_source.get(deferred_to) if isinstance(deferred_to, str) else None
        if not target or target.get("kind") != "backlog" or target.get("owner") != owner:
            problems.append("deferred_to must name a backlog record of the same owner")
    elif "deferred_to" in record:
        problems.append("deferred_to is for deferred requests only")

    target = record.get("target")
    if disposition == "transferred":
        valid = (
            isinstance(target, dict)
            and set(target) == {"repository", "path"}
            and isinstance(target["repository"], str)
            and OWNER.fullmatch(target["repository"])
            and isinstance(target["path"], str)
            and target["path"].strip()
        )
        if not valid:
            problems.append("a transferred record needs target {repository, path}")
    elif "target" in record:
        problems.append("target is for transferred records only")

    protected = record.get("protected", [])
    if isinstance(protected, list):
        for citation in protected:
            problems += citation_problems(citation, roots)
    return problems


def validate(ledger: dict, roots: dict[str, Path]) -> list[tuple[str, str]]:
    """Return (source_key, reason) for every error, in ledger order."""
    errors: list[tuple[str, str]] = []
    if ledger.get("format") != 1:
        errors.append(("-", "format must be 1"))
    private_repositories = ledger.get("private_repositories", [])
    if not isinstance(private_repositories, list) or not all(
        isinstance(item, str) and OWNER.fullmatch(item) for item in private_repositories
    ):
        errors.append(("-", "private_repositories must be a list of <owner>/<repo>"))
        private_repositories = []
    records = ledger["records"]
    by_source: dict[str, dict] = {}
    for record in records:
        source = record.get("source_key")
        if isinstance(source, str) and source and source not in by_source:
            by_source[source] = record
    seen: set[str] = set()
    keys: dict[tuple[str, str], str] = {}
    for index, record in enumerate(records):
        source = record.get("source_key")
        label = source if isinstance(source, str) and source else f"record[{index}]"
        if not isinstance(source, str) or not source:
            errors.append((label, "source_key must be a non-empty string"))
        elif source in seen:
            errors.append((label, "duplicate source_key"))
        seen.add(label)
        for reason in record_problems(record, by_source, private_repositories, roots):
            errors.append((label, reason))
        key, owner = record.get("key"), record.get("owner")
        if record.get("disposition") == "issue" and isinstance(key, str) and isinstance(owner, str):
            if (owner, key) in keys:
                errors.append((label, f"duplicate key {key} for {owner} (also {keys[owner, key]})"))
            else:
                keys[owner, key] = label
    return errors


def existing_issue(existing: list[dict], owner: str, key: str) -> str | None:
    """The URL of the lowest-numbered issue in owner's repository with an exact Key line."""
    wanted = owner.lower()
    found = []
    for issue in existing:
        url, body = issue.get("url"), issue.get("body")
        match = ISSUE_URL.fullmatch(url) if isinstance(url, str) else None
        if not match or f"{match[1]}/{match[2]}".lower() != wanted or not isinstance(body, str):
            continue
        if f"Key: {key}" in body.splitlines():
            found.append((int(match[3]), url))
    return min(found)[1] if found else None


def plan_lines(ledger: dict, existing: list[dict]) -> tuple[list[str], list[tuple[str, str]]]:
    """One line per issue record: reuse <url> or create <owner> <key>."""
    lines: list[str] = []
    errors: list[tuple[str, str]] = []
    created: set[tuple[str, str]] = set()
    for index, record in enumerate(ledger["records"]):
        if record.get("disposition") != "issue":
            continue
        label = record.get("source_key") or f"record[{index}]"
        owner, key = record.get("owner"), record.get("key")
        if not isinstance(owner, str) or not isinstance(key, str):
            errors.append((label, "an issue record needs an owner and a key"))
            continue
        if (owner, key) in created:
            errors.append((label, f"duplicate key {key} for {owner}"))
            continue
        created.add((owner, key))
        url = record.get("url") or existing_issue(existing, owner, key)
        lines.append(f"reuse {url}" if url else f"create {owner} {key}")
    return lines, errors


def root_argument(value: str) -> tuple[str, Path]:
    repository, separator, checkout = value.partition("=")
    if not separator or not OWNER.fullmatch(repository) or not checkout:
        raise argparse.ArgumentTypeError(f"expected <owner>/<repo>=<checkout>, got {value!r}")
    return repository, Path(checkout)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="validate a ledger")
    check.add_argument("ledger", type=Path)
    check.add_argument(
        "--root",
        action="append",
        default=[],
        type=root_argument,
        metavar="<owner>/<repo>=<checkout>",
        help="checkout of a source repository (repeatable)",
    )
    plan = commands.add_parser("plan", help="print reuse or create for each issue record")
    plan.add_argument("ledger", type=Path)
    plan.add_argument(
        "--existing", type=Path, help="JSON array of gh issue list --json number,url,body"
    )
    return parser


def read_existing(path: Path | None) -> list[dict]:
    if path is None:
        return []
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LedgerError(f"cannot read existing issues {path}: {error}") from error
    if not isinstance(existing, list) or not all(isinstance(item, dict) for item in existing):
        raise LedgerError(f"existing issues {path} must be a JSON array of objects")
    return existing


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        ledger = load_ledger(args.ledger)
        if args.command == "check":
            roots = {}
            for repository, checkout in args.root:
                if not checkout.is_dir():
                    raise LedgerError(f"--root {repository}: {checkout} is not a directory")
                roots[repository] = checkout
            errors = validate(ledger, roots)
        else:
            lines, errors = plan_lines(ledger, read_existing(args.existing))
            for line in lines:
                print(line)
    except LedgerError as error:
        print(error, file=sys.stderr)
        return 2
    for source, reason in errors:
        print(f"FAIL {source}: {reason}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
