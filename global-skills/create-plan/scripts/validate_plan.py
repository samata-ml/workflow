#!/usr/bin/env python3
"""Validate the structure of Markdown implementation plans (standard library only).

Checks plan metadata, required sections, task fields, placeholders, and
specification index consistency when specification/README.md exists.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

# Share one definition of reviewed content and verification status across global skills.
REVIEW_SCRIPTS = Path(__file__).resolve().parents[2] / "verify-plan" / "scripts"
sys.path.insert(0, str(REVIEW_SCRIPTS))
import review_gate  # noqa: E402
from plan_index import parse as parse_index  # noqa: E402
from plan_index import worktree_receipt  # noqa: E402
from plan_records import BACKLOG, parse_backlog  # noqa: E402
from plan_operations import assert_readable, is_history_path, read_bytes  # noqa: E402
import plan_history  # noqa: E402
from plan_structure import TASK_HEADING, structure_errors  # noqa: E402

SPEC_DIR = Path("specification")
PLANS_DIR = SPEC_DIR / "plans"
SPEC_INDEX = SPEC_DIR / "README.md"

REQUIRED_SECTIONS = (
    "Goal",
    "Scope",
    "Codebase context",
    "Technical decisions",
    "Implementation tasks",
    "Verification and definition of done",
    "Risks and open questions",
    "Escalations",
    "Review fixes",
    "Implementation and verification log",
    "Plan review history",
    "Change log",
)

TASK_FIELDS = (
    "Depends on",
    "Risk",
    "Likely files",
    "Must not touch",
    "Implementation",
    "Acceptance criteria",
    "Verification",
    "Progress",
)

METADATA = re.compile(
    r"^\*\*Status:\*\* (stub|draft|ready-for-review|ready|implemented|archived) \| \*\*Updated:\*\* (\S+)$"
)
PLACEHOLDER = re.compile(
    r"<(?:[A-Z][^<>\n]*|path|command|exact/path|existing command|guide-id|section|n–m|path or API)>"
    r"|YYYY-MM-DD"
)
CHECKBOX = re.compile(r"^[ \t]*- \[([ xX])\] (.+)$", re.MULTILINE)
SPEC_STATUS = re.compile(r"^\*{0,2}Status:\*{0,2}\s*([A-Za-z-]+)")


def strip_code_blocks(text: str) -> str:
    return re.sub(r"^```.*?^```", "", text, flags=re.MULTILINE | re.DOTALL)


def section_body(text: str, name: str) -> str | None:
    heading = re.search(rf"^## {re.escape(name)}\s*$", text, re.MULTILINE)
    if heading is None:
        return None
    following = re.search(r"^## ", text[heading.end() :], re.MULTILINE)
    return (
        text[heading.end() : heading.end() + following.start()]
        if following
        else text[heading.end() :]
    )


def validate_spec_index() -> list[str]:
    """Compare each spec's status line against its row in specification/README.md."""
    errors: list[str] = []
    if not SPEC_INDEX.is_file():
        return errors
    for line in SPEC_INDEX.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\|\s*\[[^\]]+\]\(([^)]+\.md)\)\s*\|\s*([A-Za-z-]+)\s*\|", line)
        if not m:
            continue
        rel, index_status = m.groups()
        spec_path = SPEC_DIR / rel
        if not spec_path.is_file():
            errors.append(f"Spec listed in {SPEC_INDEX} does not exist: {spec_path}")
            continue
        for spec_line in spec_path.read_text(encoding="utf-8").splitlines()[:15]:
            sm = SPEC_STATUS.match(spec_line.strip())
            if sm:
                actual_status = sm.group(1).lower()
                if actual_status != index_status.lower():
                    errors.append(
                        f"Status mismatch for {spec_path}: file says '{actual_status}', index says '{index_status}'"
                    )
                break
    return errors


def validate(path: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if path.resolve() == BACKLOG.resolve():
        return [f"{path} is the project backlog"], []
    if is_history_path(path):
        return [f"{path} is a plan history file; pass the plan"], []
    if not path.exists() or not path.is_file():
        return [f"File does not exist: {path}"], []

    text = path.read_bytes().decode("utf-8")
    try:
        destination = worktree_receipt(path, text)
        if destination:
            return [], [f"Archive receipt points to {destination}"]
    except (ValueError, OSError) as error:
        return [str(error)], []
    lines = text.splitlines()
    if not lines or not lines[0].startswith("# "):
        errors.append("Plan must start with a single '# <Title>' H1 heading.")

    archived_path = path.parent.name == "archive"
    legacy_archive = review_gate.legacy_archive(text, path)
    try:
        combined, history = plan_history.combine(path, text)
    except (ValueError, OSError) as error:
        return [str(error)], warnings
    try:
        meta = (
            review_gate.metadata(text)
            if not legacy_archive
            else {"status": "archived", "version": 1}
        )
        status = meta["status"]
        if meta["version"] == 1 and not legacy_archive:
            raise ValueError(f"v1 header; run bun run plans:review migrate {path}")
        if not legacy_archive:
            review_gate.check(combined, require_ready=status in {"ready", "implemented"})
    except ValueError as exc:
        errors.append(str(exc))
        return errors, warnings

    if (status == "archived") != archived_path:
        errors.append("Archived status and archive directory must agree")
    plans_index = PLANS_DIR / "README.md"
    try:
        _, rows, _ = parse_index(plans_index.read_text(encoding="utf-8"))
        row = rows.get(path.name)
        if row is None or (PLANS_DIR / row.link[2]).resolve() != path.resolve():
            errors.append(f"Plan is not listed in {plans_index}")
        elif row.fields[1] != status:
            errors.append(f"Status in {plans_index} does not match plan status '{status}'")
    except (OSError, ValueError) as error:
        errors.append(str(error))
    if status == "archived":
        return errors, warnings

    if status == "stub":
        for sec in ("Goal", "Scope", "Risks and open questions"):
            if section_body(text, sec) is None:
                errors.append(f"Stub plan missing required section: ## {sec}")
        return errors, warnings

    if status not in {"ready", "implemented"}:
        errors.extend(structure_errors(text))

    if not history.inline:
        errors.extend(plan_history.sidecar_errors(path, text, history))
    history_names = set(plan_history.HISTORY_SECTIONS)
    for section in REQUIRED_SECTIONS:
        if not history.inline and section in history_names:
            continue
        if section_body(text, section) is None:
            errors.append(f"Missing required section: ## {section}")

    order = [
        "Goal",
        "Scope",
        "Required reading",
        "Codebase context",
        "Technical decisions",
        "Specification changes",
        "Implementation tasks",
        "Verification and definition of done",
        "Risks and open questions",
        "Escalations",
        "Review fixes",
        "Implementation and verification log",
        "Plan review history",
        "Change log",
    ]
    found = [name for name in review_gate.sections(text) if name in order]
    if found != sorted(found, key=order.index):
        errors.append("Sections out of order")

    prose = re.sub(r"`[^`\n]*`", "", strip_code_blocks(text))
    if re.search(r"<[A-Z][^<>\n]*>|YYYY-MM-DDTHH:MM:SSZ", prose):
        errors.append(f"{status} plan still contains template placeholders.")

    tasks_section = section_body(text, "Implementation tasks")
    if tasks_section is not None:
        headings = list(TASK_HEADING.finditer(tasks_section))
        if not headings:
            errors.append(
                "No tasks formatted as '### T1 — <Title>' found under Implementation tasks."
            )
        for i, match in enumerate(headings):
            end = headings[i + 1].start() if i + 1 < len(headings) else len(tasks_section)
            block = tasks_section[match.start() : end]
            tid = match.group(1)
            for field in TASK_FIELDS:
                if f"**{field}:**" not in block:
                    errors.append(f"{tid} missing '**{field}:**'.")
            positions = [
                block.find(f"**{field}:**") for field in TASK_FIELDS if f"**{field}:**" in block
            ]
            if positions != sorted(positions):
                errors.append(f"{tid} fields out of order")
            dep = re.search(r"^- \*\*Depends on:\*\*\s*(.*)$", block, re.M)
            if dep:
                value = dep.group(1).strip()
                if value != "None" and not re.fullmatch(r"T[1-9]\d*(?:, T[1-9]\d*)*", value):
                    errors.append(f"{tid} invalid Depends on")
                elif value != "None" and any(
                    d not in [h.group(1) for h in headings[:i]] for d in value.split(", ")
                ):
                    errors.append(f"{tid} dependency must name an earlier task")
            risk = re.search(r"^- \*\*Risk:\*\*\s*(.*)$", block, re.M)
            if risk and not re.fullmatch(r"routine|needs care — \S.*", risk.group(1).strip()):
                errors.append(f"{tid} invalid Risk")

    spec_changes = section_body(text, "Specification changes")
    if spec_changes is not None and status == "implemented":
        items = CHECKBOX.findall(strip_code_blocks(spec_changes))
        open_items = [label for mark, label in items if mark.lower() != "x"]
        if open_items:
            errors.append("Implemented/archived plan has unticked ## Specification changes items.")

    risks = section_body(text, "Risks and open questions") or ""
    if len(re.findall(r"^- \*\*Blocking:\*\*", risks, re.M)) != 1:
        errors.append("Risks must contain exactly one Blocking line")
    for sec, pattern in (
        ("Escalations", r"- \[[ xX]\] \*\*E[1-9]\d* \((?:T|R)[1-9]\d*\):\*\* \S.*"),
        ("Review fixes", r"- \[[ xX]\] \*\*R[1-9]\d*\*\* `[^`]+` `[^`]+` — .+ Test: .+"),
    ):
        body = section_body(text, sec) or ""
        for line in body.strip().splitlines():
            if line.strip() and line.strip() != "None." and not re.fullmatch(pattern, line):
                errors.append(f"Malformed {sec} item")
    log = section_body(history.text, "Implementation and verification log") or ""
    if not any(
        re.sub(r"\s+", " ", line).replace(" |", "|").replace("| ", "|")
        == "|When (UTC)|Task|Agent (model)|Outcome / commands / evidence|"
        for line in log.splitlines()
    ):
        errors.append("Missing implementation log table header")
    for line in log.splitlines():
        if not (line.strip().startswith("|") and line.strip().endswith("|")):
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        if (
            len(cells) == 4
            and cells[1] != "Task"
            and not re.fullmatch(r":?-+:?", cells[1])
            and not re.fullmatch(r"T[1-9]\d*|R[1-9]\d*|Review|Implement|Migration|—", cells[1])
        ):
            errors.append("Invalid implementation log Task cell")

    return errors, warnings


def report(name: Path, errors: list[str], warnings: list[str]) -> bool:
    stream = sys.stderr if errors else sys.stdout
    print(f"{'FAIL' if errors else 'PASS'} {name}", file=stream)
    for error in errors:
        print(f"  - {error}", file=stream)
    for warning in warnings:
        print(f"  ! {warning}", file=stream)
    stream.flush()
    return bool(errors)


DESCRIPTION_WARN_BYTES = 250


def description_warnings(rows: dict) -> list[str]:
    """Messages for index Description cells over the byte cap, in row order."""
    messages = []
    for row in rows.values():
        size = len(row.fields[4].encode("utf-8"))
        if size > DESCRIPTION_WARN_BYTES:
            messages.append(f"description for {row.link[2]} is {size} bytes (over 250)")
    return messages


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "plans",
        nargs="*",
        type=Path,
        help="Markdown plan file(s) to validate (defaults to specification/plans/*.md)",
    )
    args = parser.parse_args()
    plans = args.plans or (
        sorted(
            [p for p in PLANS_DIR.glob("*.md") if p.name not in {"README.md", BACKLOG.name}]
            + list((PLANS_DIR / "archive").glob("*.md"))
        )
        if PLANS_DIR.is_dir()
        else []
    )
    failed = False
    try:
        assert_readable(Path.cwd().resolve())
        index = PLANS_DIR / "README.md"
        if not args.plans:
            parse_backlog(read_bytes(BACKLOG))
        if not args.plans and index.is_file():
            _, rows, _ = parse_index(index.read_text(encoding="utf-8"))
            for row in rows.values():
                if not (PLANS_DIR / row.link[2]).is_file():
                    print(f"FAIL {index}: orphan plan row for {row.link[2]}", file=sys.stderr)
                    failed = True
            for message in description_warnings(rows):
                print(f"WARN {index}: {message}")
    except (ValueError, OSError) as error:
        print(f"FAIL {PLANS_DIR}: {error}", file=sys.stderr)
        return 1
    if not plans:
        print(f"No plans found in {PLANS_DIR}/")
        return int(failed)
    for plan in plans:
        failed |= report(plan, *validate(plan))
    if SPEC_INDEX.is_file():
        failed |= report(SPEC_INDEX, validate_spec_index(), [])
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
