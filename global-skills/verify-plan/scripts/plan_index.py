"""Read and update the five-column implementation plan index."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re


HEADER = ("Plan", "Status", "Authors", "Reviewer", "Description")
PLAN_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
PATH = re.compile(r"(?:archive/)?[a-z0-9][a-z0-9-]*\.md")
DIVIDER = re.compile(r":?-+:?")
RECEIPT_MARKER = "<!-- plan-archive-receipt"


def receipt_destination(path: Path, text: str, read_file) -> Path | None:
    """Recognise and validate a canonical archive receipt using the supplied reader.

    The reader returns UTF-8 text, or None for a missing or unsafe path. This
    permits the same checks against a worktree, projected transaction or Git tree.
    """
    if not text.startswith(RECEIPT_MARKER):
        return None
    if (
        path.parent.name != "plans"
        or path.parent.parent.name != "specification"
        or not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.md", path.name)
    ):
        raise ValueError(f"Invalid archive receipt path: {path}")
    expected = f"<!-- plan-archive-receipt: 1 -->\n\n[Archived plan](archive/{path.name})\n"
    if text != expected:
        raise ValueError(f"Malformed archive receipt: {path}")
    destination = path.parent / "archive" / path.name
    archived = read_file(destination)
    index = read_file(path.parent / "README.md")
    if archived is None or index is None:
        raise ValueError(f"Dangling archive receipt: {path}; expected {destination}")
    # Import lazily: review_gate itself uses this module.
    import review_gate

    if review_gate.metadata(archived)["status"] != "archived":
        raise ValueError(f"Archive receipt destination is not archived: {destination}")
    review_gate.check(archived)
    _, rows, _ = parse(index)
    require_row(rows, f"archive/{path.name}", "archived")
    return destination


def worktree_receipt(path: Path, text: str) -> Path | None:
    """Validate a receipt without following symlinks in its recorded paths."""

    def read_file(candidate: Path) -> str | None:
        if (
            candidate.is_symlink()
            or candidate.parent.is_symlink()
            or candidate.parent.parent.is_symlink()
            or not candidate.is_file()
        ):
            return None
        return candidate.read_bytes().decode("utf-8")

    if (path.is_symlink() or path.parent.is_symlink()) and text.startswith(RECEIPT_MARKER):
        raise ValueError(f"Archive receipt is a symlink: {path}")
    return receipt_destination(path, text, read_file)


def cells(line: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


@dataclass(frozen=True)
class Row:
    number: int
    fields: list[str]
    link: re.Match


def parse(index: str) -> tuple[list[str], dict[str, Row], int]:
    lines = index.splitlines(keepends=True)
    headers = [i for i, line in enumerate(lines) if tuple(cells(line)) == HEADER]
    if len(headers) != 1:
        raise ValueError("Expected exactly one five-column plan index table")
    end = headers[0] + 1
    if (
        end >= len(lines)
        or len(cells(lines[end])) != 5
        or not all(DIVIDER.fullmatch(field) for field in cells(lines[end]))
    ):
        raise ValueError("Missing plan index table divider")
    end += 1
    rows: dict[str, Row] = {}
    while end < len(lines) and lines[end].lstrip().startswith("|"):
        fields = cells(lines[end])
        link = PLAN_LINK.fullmatch(fields[0]) if len(fields) == 5 else None
        if not link or not PATH.fullmatch(link[2]):
            raise ValueError(f"Malformed plan index row at line {end + 1}")
        key = PurePosixPath(link[2]).name
        if key in rows:
            raise ValueError(
                f"Duplicate plan index rows for {key} at lines {rows[key].number + 1} and {end + 1}"
            )
        rows[key] = Row(end, fields, link)
        end += 1
    return lines, rows, end


def index_path(plan: Path) -> Path | None:
    directory = plan.parent if plan.parent.name != "archive" else plan.parent.parent
    if directory.name == "plans" and directory.parent.name == "specification":
        return directory / "README.md"
    return None


def require_row(rows: dict[str, Row], source: str, status: str | None) -> Row:
    row = rows.get(PurePosixPath(source).name)
    if row is None or row.link[2] != source:
        raise ValueError(f"Plan index has no row for {source}")
    if status is not None and row.fields[1] != status:
        raise ValueError(f"Plan index for {source} is {row.fields[1]}; expected {status}")
    return row


def rewrite(
    index: str,
    source: str,
    old_status: str | None,
    status: str,
    authors: str | None,
    reviewer: str | None,
    *,
    destination: str | None = None,
    description: str | None = None,
) -> str:
    lines, rows, end = parse(index)
    name = PurePosixPath(source).name
    if description is not None:
        if name in rows or old_status != "draft" or status != "ready-for-review":
            raise ValueError("An explicit new-plan description requires a new draft submission")
        if not description.strip():
            raise ValueError("New-plan description must not be empty")
        fields = [
            f"[{name}]({source})",
            status,
            authors,
            reviewer,
            " ".join(description.split()).replace("|", "\\|"),
        ]
        lines.insert(end, render(fields))
    else:
        row = require_row(rows, source, old_status)
        link = f"[{row.link[1]}]({destination})" if destination else row.fields[0]
        fields = [link, status, authors or row.fields[2], reviewer or row.fields[3], row.fields[4]]
        lines[row.number] = render(fields)
    return "".join(lines)


def render(fields: list[str]) -> str:
    return "| " + " | ".join(fields) + " |\n"


def reconcile(main_index: str, plan_index: str, base_index: str, source: str) -> str:
    """Return MAIN_INDEX with the row for SOURCE taken from PLAN_INDEX.

    The row is replaced in place, or appended at the end of the table when main has none. Any
    other difference between PLAN_INDEX and BASE_INDEX raises ValueError, as does a table that
    does not parse, so another plan's row or the surrounding text never changes silently.
    """
    name = PurePosixPath(source).name
    main_lines, main_rows, main_end = parse(main_index)
    plan_lines, plan_rows, plan_end = parse(plan_index)
    base_lines, base_rows, base_end = parse(base_index)

    def surround(lines, rows, end):
        return lines[: end - len(rows) - 2], lines[end:]

    if surround(plan_lines, plan_rows, plan_end) != surround(base_lines, base_rows, base_end):
        raise ValueError("The plan changed the plan index outside its table rows")
    if name not in plan_rows:
        raise ValueError(f"The plan index has no row for {name}")
    for key in {*plan_rows, *base_rows} - {name}:
        plan_row, base_row = plan_rows.get(key), base_rows.get(key)
        if (plan_row is None) != (base_row is None) or (
            plan_row is not None and plan_lines[plan_row.number] != base_lines[base_row.number]
        ):
            raise ValueError(f"The plan changed the plan index row for {key}")
    row = plan_lines[plan_rows[name].number]
    if not row.endswith("\n"):
        row += "\n"
    if name in main_rows:
        main_lines[main_rows[name].number] = row
    else:
        if main_lines[main_end - 1] and not main_lines[main_end - 1].endswith("\n"):
            main_lines[main_end - 1] += "\n"
        main_lines.insert(main_end, row)
    return "".join(main_lines)
