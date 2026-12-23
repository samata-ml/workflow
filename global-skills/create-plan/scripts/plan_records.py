"""Repository-local backlog and request record commands."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys

SKILLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SKILLS / "verify-plan" / "scripts"))

import plan_history
import plan_index
import plan_operations
from plan_operations import Change, assert_readable, checked_path, operation, read_bytes
import review_gate


BACKLOG = Path("specification/plans/BACKLOG.md")
REQUESTS = Path("specification/requests")
KEY = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SOURCE_PATH = re.compile(r"[A-Za-z0-9_./-]+(?:#[A-Za-z0-9_.:-]+)?")
REQUEST_SOURCE = re.compile(r"([a-z0-9-]+):request/(\d{4}-\d\d-\d\d-[a-z0-9-]+)#Q[1-9]\d*")
HISTORICAL = re.compile(r"[a-z0-9-]+@[0-9a-f]{7,64}:(.+)")
ANCHOR = re.compile(r'<a id="([a-z0-9-]+)"></a> `([a-z0-9-]+)`')
HEADER = "| Key | Summary | Sources | State |\n| --- | --- | --- | --- |\n"


@dataclass(frozen=True)
class Item:
    key: str
    summary: str
    sources: tuple[str, ...]
    plan: str | None = None


def source_path(source: str) -> None:
    if not SOURCE_PATH.fullmatch(source):
        raise ValueError(f"Invalid backlog source: {source}")
    path = PurePosixPath(source.split("#", 1)[0])
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"Backlog source must be repository-relative: {source}")


def validate_source(source: str, root: Path | None = None) -> None:
    if REQUEST_SOURCE.fullmatch(source):
        return
    historical = HISTORICAL.fullmatch(source)
    if historical:
        source_path(historical[1])
        return
    source_path(source)
    if root is not None:
        path = checked_path(root, root / source.partition("#")[0])
        if not path.is_file():
            raise ValueError(f"Backlog source does not exist: {source}")


def only_text(summary: str) -> str:
    value = " ".join(summary.split())
    if not value:
        raise ValueError("A backlog summary must not be empty")
    return value


def parse_backlog(data: bytes | None) -> dict[str, Item]:
    if data is None:
        return {}
    text = data.decode("utf-8")
    if text.splitlines()[:3] != ["# Backlog", "", "<!-- backlog-format: 1 -->"]:
        raise ValueError("Expected a version 1 backlog")
    sections = review_gate.sections(text)
    if list(sections) != ["Deferred", "Planned"]:
        raise ValueError("Backlog must have Deferred and Planned sections")
    items: dict[str, Item] = {}
    owners: dict[str, str] = {}
    for name, content in sections.items():
        rows = [plan_index.cells(line) for line in content.splitlines() if line.strip()]
        if (
            not rows
            or rows[0] != ["Key", "Summary", "Sources", "State"]
            or len(rows) < 2
            or (
                len(rows[1]) != 4 or not all(plan_index.DIVIDER.fullmatch(part) for part in rows[1])
            )
        ):
            raise ValueError(f"Malformed backlog table in {name}")
        for line in rows[2:]:
            if len(line) != 4:
                raise ValueError(f"Expected four backlog columns in {name}")
            anchor = ANCHOR.fullmatch(line[0])
            if not anchor or anchor[1] != anchor[2] or not KEY.fullmatch(anchor[1]):
                raise ValueError(f"Malformed backlog key/anchor: {line[0]}")
            key = anchor[1]
            if key in items:
                raise ValueError(f"Duplicate backlog key: {key}")
            sources = []
            for cell in line[2].split(", "):
                if not cell.startswith("`") or not cell.endswith("`"):
                    raise ValueError(f"Malformed source for backlog item {key}")
                source = cell[1:-1]
                validate_source(source)
                if source in owners:
                    raise ValueError(f"Backlog source {source} appears more than once")
                owners[source] = key
                sources.append(source)
            plan = None
            if name == "Planned":
                link = re.fullmatch(r"planned \(\[plan\]\(([^)]+)\)\)", line[3])
                if not link or not plan_index.PATH.fullmatch(link[1]):
                    raise ValueError(f"Expected a plan link for backlog key {key}")
                plan = link[1]
            elif line[3] != "deferred":
                raise ValueError(f"Expected deferred state for backlog key {key}")
            summary = only_text(html.unescape(line[1].replace("\\|", "|")))
            items[key] = Item(key, summary, tuple(sources), plan)
    return items


FROZEN_MARK = "label%3Adeferred"


def frozen_backlog(data: bytes | None) -> str | None:
    """Return the label-search URL when the backlog preamble marks it frozen, else None."""
    if data is None:
        return None
    text = data.decode("utf-8")
    preamble = text.split("\n## ", 1)[0]
    if FROZEN_MARK not in preamble:
        return None
    link = re.search(r"https?://[^\s)]*" + re.escape(FROZEN_MARK) + r"[^\s)]*", preamble)
    return link[0] if link else FROZEN_MARK


def refuse_frozen(data: bytes | None) -> None:
    url = frozen_backlog(data)
    if url is not None:
        raise ValueError(f"Backlog is frozen; record deferred work as an issue: {url}")


def render_backlog(items: dict[str, Item]) -> bytes:
    sections = [[], []]
    for item in sorted(items.values(), key=lambda row: row.key):
        key = item.key
        summary = html.escape(item.summary, quote=False).replace("\\", "&#92;").replace("|", "\\|")
        sources = ", ".join(f"`{source}`" for source in item.sources)
        state = f"planned ([plan]({item.plan}))" if item.plan else "deferred"
        sections[bool(item.plan)].append([f'<a id="{key}"></a> `{key}`', summary, sources, state])
    result = "# Backlog\n\n<!-- backlog-format: 1 -->\n"
    for title, rows in zip(("Deferred", "Planned"), sections):
        result += f"\n## {title}\n\n"
        columns = ["Key", "Summary", "Sources", "State"]
        widths = [max(len(cell) for cell in values) for values in zip(columns, *rows)]
        widths = [max(width, 3) for width in widths]
        for row in [columns, ["-" * width for width in widths], *rows]:
            result += (
                "| " + " | ".join(cell.ljust(width) for cell, width in zip(row, widths)) + " |\n"
            )
    return result.encode("utf-8")


def merge_item(items: dict[str, Item], key: str, summary: str, sources: list[str]) -> bool:
    if not KEY.fullmatch(key):
        raise ValueError(f"Invalid backlog key: {key}")
    summary = only_text(summary)
    existing = items.get(key)
    if existing and existing.summary != summary:
        raise ValueError(f"Backlog key {key} already has a different summary")
    registered = {source: item.key for item in items.values() for source in item.sources}
    for source in sources:
        if source in registered and registered[source] != key:
            raise ValueError(f"Source {source} belongs to backlog key {registered[source]}")
    original = existing.sources if existing else ()
    all_sources = tuple(sorted(set(original).union(sources)))
    updated = Item(key, summary, all_sources, existing.plan if existing else None)
    items[key] = updated
    return updated != existing


def put_backlog(root: Path, key: str, summary: str, sources: list[str], command: str) -> str:
    with operation(root, command) as transaction:
        path = root / BACKLOG
        original = read_bytes(checked_path(root, path))
        items = parse_backlog(original)
        for source in sources:
            validate_source(source, root)
        if not merge_item(items, key, summary, sources):
            return f"NOOP: {key}"
        refuse_frozen(original)
        transaction.commit([Change(path, original, render_backlog(items))])
        return f"BACKLOG: {key}"


def promote(root: Path, key: str, target: Path, command: str) -> str:
    if (
        target.parent != BACKLOG.parent
        or target.name == BACKLOG.name
        or not plan_index.PATH.fullmatch(target.name)
    ):
        raise ValueError("Promotion requires a canonical active plan path")
    with operation(root, command) as transaction:
        path = root / BACKLOG
        original = read_bytes(checked_path(root, path))
        items = parse_backlog(original)
        item = items.get(key)
        if item is None:
            raise ValueError(f"Unknown backlog key: {key}")
        plan_path = checked_path(root, root / target)
        plan_text = review_gate.read(plan_path)
        metadata = review_gate.metadata(plan_text)
        _, rows, _ = plan_index.parse((plan_path.parent / "README.md").read_text(encoding="utf-8"))
        row = rows.get(target.name)
        if (
            metadata["status"] in {"stub", "archived"}
            or row is None
            or row.link[2] != target.name
            or row.fields[1] != metadata["status"]
        ):
            raise ValueError("Promotion requires an indexed active non-stub plan")
        if f"BACKLOG.md#{key}" not in plan_text and not any(
            source in plan_text for source in item.sources
        ):
            raise ValueError(f"{target} must explicitly take responsibility for {key}")
        if item.plan == target.name:
            return f"NOOP: {key}"
        if item.plan is not None:
            raise ValueError(f"{key} is already planned in {item.plan}")
        for source in item.sources:
            request = REQUEST_SOURCE.fullmatch(source)
            if (
                request
                and not (
                    root / REQUESTS / "archive" / (source.split("#", 1)[0].split("/")[-1] + ".md")
                ).is_file()
            ):
                raise ValueError(f"Archive the source request before promoting {key}")
        refuse_frozen(original)
        items[key] = replace(item, plan=target.name)
        transaction.commit([Change(path, original, render_backlog(items))])
        return f"PLANNED: {key}"


def history_split(root: Path, plan: Path, command: str) -> str:
    """Move the three history sections of an active plan into its sidecar, byte for byte."""
    plan = plan if not plan.is_absolute() else plan.relative_to(root)
    if plan.parent.name == "archive":
        raise ValueError(f"{plan} is archived; archived plans keep their history inline")
    if plan_operations.is_history_path(root / plan):
        raise ValueError(f"{plan} is a plan history file; pass the plan")
    with operation(root, command) as transaction:
        path = checked_path(root, root / plan)
        original = read_bytes(path)
        if original is None:
            raise ValueError(f"Plan not found: {plan}")
        text = original.decode("utf-8")
        info = review_gate.metadata(text)
        if info["status"] in {"stub", "archived"}:
            raise ValueError(f"A {info['status']} plan cannot be split")
        if plan_history.sidecar_path(path, text) is not None:
            raise ValueError(f"{plan} already has a history pointer")
        sidecar = path.parent / "history" / path.name
        if read_bytes(checked_path(root, sidecar)) is not None:
            raise ValueError(f"History sidecar already exists: {sidecar.relative_to(root)}")
        spans = {}
        for name in plan_history.HISTORY_SECTIONS:
            found = list(re.finditer(rf"^## {re.escape(name)}[ \t]*$", text, re.MULTILINE))
            if len(found) != 1:
                raise ValueError(f"{plan} needs exactly one ## {name} to be split")
            following = re.search(r"^## ", text[found[0].end() :], re.MULTILINE)
            end = found[0].end() + following.start() if following else len(text)
            spans[name] = (found[0].start(), end)
        remaining, pieces = text, {}
        for name, (start, end) in sorted(spans.items(), key=lambda item: -item[1][0]):
            pieces[name] = remaining[start:end].rstrip("\n") + "\n"
            remaining = remaining[:start] + remaining[end:]
        remaining = remaining.rstrip("\n") + "\n"
        lines = remaining.splitlines()
        if len(lines) < 9 or lines[7] != "":
            raise ValueError(f"{plan} has an unrecognised header")
        pointed = "\n".join(lines[:8] + [plan_history.pointer(path.stem), ""] + lines[8:]) + "\n"
        title = lines[0].removeprefix("# ")
        sidecar_text = (
            f"# History: {title}\n\n**Plan:** [../{path.stem}.md](../{path.stem}.md)\n\n"
            + "\n".join(pieces[name] for name in plan_history.HISTORY_SECTIONS)
        )
        ready = info["status"] in {"ready", "implemented"}
        before_result = review_gate.check(text, require_ready=ready)
        combined, stored = plan_history.combine(path, pointed, sidecar_text)
        if review_gate.check(combined, require_ready=ready) != before_result:
            raise ValueError("The split changes the plan check result")
        algorithm = review_gate.stamp_algorithm(text, info)
        if algorithm(text) != algorithm(pointed) or algorithm(text) != algorithm(combined):
            raise ValueError("The split changes the plan fingerprint")
        problems = plan_history.sidecar_errors(path, pointed, stored)
        if problems:
            raise ValueError("; ".join(problems))
        transaction.commit(
            [
                Change(path, original, pointed.encode("utf-8")),
                Change(sidecar, None, sidecar_text.encode("utf-8")),
            ]
        )
        return f"OK: {plan} history moved to {sidecar.relative_to(root)}"


def setup_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    split = commands.add_parser("history-split")
    split.add_argument("plan", type=Path)
    add = commands.add_parser("backlog-add")
    add.add_argument("--key", required=True)
    add.add_argument("--summary", required=True)
    add.add_argument("--source", action="append", required=True)
    listing = commands.add_parser("backlog-list")
    listing.add_argument("--all", action="store_true")
    promotion = commands.add_parser("backlog-promote")
    promotion.add_argument("--key", required=True)
    promotion.add_argument("--plan", required=True, type=Path)
    commands.add_parser("inventory")
    reconcile = commands.add_parser("reconcile")
    reconcile.add_argument("--apply", action="store_true")
    attestation = commands.add_parser("request-attest")
    attestation.add_argument("request", type=Path)
    attestation.add_argument("--agent")
    attestation.add_argument("--model")
    decision = commands.add_parser("request-decide")
    decision.add_argument("request", type=Path)
    decision.add_argument("--status", choices=("planned", "declined"), required=True)
    decision.add_argument("--plan", type=Path)
    decision.add_argument("--reason")
    return parser


def main() -> int:
    args = setup_parser().parse_args()
    root = Path.cwd().resolve()
    command = shlex.join(["bun", "run", "plans:records", *sys.argv[1:]])
    try:
        if args.command == "history-split":
            print(history_split(root, args.plan, command))
        elif args.command == "backlog-add":
            print(put_backlog(root, args.key, args.summary, args.source, command))
        elif args.command == "backlog-promote":
            print(promote(root, args.key, args.plan, command))
        elif args.command == "backlog-list":
            assert_readable(root)
            items = parse_backlog(read_bytes(checked_path(root, root / BACKLOG)))
            for item in sorted(items.values(), key=lambda row: row.key):
                if args.all or item.plan is None:
                    print(
                        f"{item.key}\t{item.summary}\t{item.plan or 'deferred'}\t{', '.join(item.sources)}"
                    )
        elif args.command == "inventory":
            from records_inventory import run_inventory

            assert_readable(root)
            run_inventory(root)
        else:
            from reconcile_requests import attest, decide, reconcile_changes

            if args.command == "reconcile" and not args.apply:
                assert_readable(root)
                for change in reconcile_changes(root):
                    print(change.path.relative_to(root))
                return 0
            with operation(root, command) as transaction:
                if transaction.recovered:
                    print("RECOVERED")
                elif args.command == "request-attest":
                    print(attest(root, transaction, args.request, args.agent, args.model))
                elif args.command == "request-decide":
                    print(
                        decide(root, transaction, args.request, args.status, args.plan, args.reason)
                    )
                else:
                    changes = reconcile_changes(root)
                    transaction.commit(changes)
                    for change in changes:
                        print(change.path.relative_to(root))
        return 0
    except (OSError, UnicodeError, ValueError) as error:
        print(f"BLOCKED: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
