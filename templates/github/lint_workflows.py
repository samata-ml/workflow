#!/usr/bin/env python3
"""Lint GitHub workflow YAML for the fork-safe PR rules (standard library only).

Usage: lint_workflows.py [path ...]

With no paths, every `*.yml` and `*.yaml` under `.github/workflows/` and
`templates/github/` is checked. Exit 0 when clean, 1 when a rule fails and 2 on
an input error. The parser is line based: it understands the block style the
hub's workflows use, and rejects nothing it cannot see.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DEFAULT_DIRS = (".github/workflows", "templates/github")
SHA_PIN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[^@\s]+)?@[0-9a-f]{40}$")
DOCKER_PIN = re.compile(r"^docker://\S+@sha256:[0-9a-f]{64}$")
IMAGE_PIN = re.compile(r"^\S+@sha256:[0-9a-f]{64}$")
FORBIDDEN_TRIGGERS = re.compile(r"\b(pull_request_target|workflow_run)\b")
SELF_HOSTED = re.compile(r"\bself-hosted\b")
SECRET_REF = re.compile(r"\bsecrets\.([A-Za-z0-9_]+)")
ALLOWED_PERMISSION_VALUES = {"read", "none"}
# A block-style mapping entry: optional list marker, a plain key, then `:` and the value.
MAPPING_ENTRY = re.compile(r"^(\s*(?:-\s+)?)([^\s\"'#{\[\-][^:]*?|-[^\s:][^:]*?):(?:\s+(.*))?$")
BLOCK_SCALAR = re.compile(r"^[|>][-+0-9]*$")


def strip_comment(line: str) -> str:
    """Remove a trailing YAML comment (a `#` at the start or after whitespace)."""
    out = []
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            break
        out.append(ch)
    return "".join(out).rstrip()


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def uses_pin_problem(value: str) -> str | None:
    """Return why a `uses:` value is not immutable, or None when it is."""
    value = unquote(value)
    if value.startswith("./"):
        return None
    if value.startswith("docker://"):
        return None if DOCKER_PIN.match(value) else "docker image is not pinned by sha256 digest"
    if SHA_PIN.match(value):
        return None
    return "action is not pinned by a full 40-hex commit SHA"


def plain_value_problems(lines: list[str]) -> list[tuple[int, str]]:
    """Return (line number, message) for plain scalars GitHub's YAML parser rejects.

    A plain (unquoted, non-block, non-flow) value may not contain `: ` or end in
    `:`. Lines inside a block scalar are content, not values, and are skipped.
    """
    found: list[tuple[int, str]] = []
    block_column = None
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        if block_column is not None:
            if indent_of(line) > block_column:
                continue
            block_column = None
        entry = MAPPING_ENTRY.match(line)
        if not entry:
            continue
        value = (entry.group(3) or "").strip()
        if not value:
            continue
        if BLOCK_SCALAR.match(value):
            block_column = len(entry.group(1))
            continue
        if value[0] in "\"'{[":
            continue
        if re.search(r":\s", value) or value.endswith(":"):
            key = entry.group(2).strip()
            message = f"{key}: plain value contains ': ' or ends in ':'"
            found.append((i + 1, message + "; quote it or use a block scalar"))
    return found


def _step_block(lines: list[str], index: int) -> tuple[int, int]:
    """Return [start, end) line indexes of the step containing `lines[index]`."""
    uses_indent = indent_of(lines[index])
    start = index
    if not lines[index].lstrip().startswith("- "):
        start = index - 1
        while start >= 0:
            text = lines[start]
            if text.strip() and indent_of(text) < uses_indent and text.lstrip().startswith("- "):
                break
            start -= 1
        start = max(start, 0)
    dash_indent = indent_of(lines[start])
    end = start + 1
    while end < len(lines):
        text = lines[end]
        if text.strip() and indent_of(text) <= dash_indent:
            break
        end += 1
    return start, end


def _permission_entries(lines: list[str], index: int) -> list[tuple[int, str, str]]:
    """Return (line number, key, value) entries of the permissions mapping at `index`."""
    head = lines[index]
    inline = head.split(":", 1)[1].strip()
    entries: list[tuple[int, str, str]] = []
    if inline.startswith("{"):
        body = inline.strip("{} ")
        for part in filter(None, (p.strip() for p in body.split(","))):
            key, _, value = part.partition(":")
            entries.append((index + 1, key.strip(), unquote(value)))
        return entries
    if inline:
        entries.append((index + 1, "", unquote(inline)))
        return entries
    base = indent_of(head)
    for j in range(index + 1, len(lines)):
        text = lines[j]
        if not text.strip():
            continue
        if indent_of(text) <= base:
            break
        key, _, value = text.strip().partition(":")
        entries.append((j + 1, key.strip(), unquote(value)))
    return entries


def lint_text(text: str, name: str = "<workflow>") -> list[str]:
    """Return one message per violated rule in the workflow `text`."""
    lines = [strip_comment(line) for line in text.splitlines()]
    problems: list[str] = []

    def fail(number: int, message: str) -> None:
        problems.append(f"{name}:{number}: {message}")

    workflow_permissions = None
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        number = i + 1
        stripped = line.strip()
        if FORBIDDEN_TRIGGERS.search(line):
            fail(number, "pull_request_target and workflow_run triggers are forbidden")
        if SELF_HOSTED.search(line):
            fail(number, "self-hosted runners are forbidden")
        for match in SECRET_REF.finditer(line):
            if match.group(1) != "GITHUB_TOKEN":
                fail(
                    number,
                    f"secrets.{match.group(1)} is forbidden; only secrets.GITHUB_TOKEN may be used",
                )
        if re.match(r"^secrets:\s*inherit\b", stripped):
            fail(number, "secrets: inherit is forbidden")
        if indent_of(line) == 0 and stripped.startswith("permissions:"):
            workflow_permissions = i
        elif stripped.startswith("permissions:"):
            for entry_number, key, value in _permission_entries(lines, i):
                if key == "" and value in {"read-all", "{}"}:
                    continue
                if value not in ALLOWED_PERMISSION_VALUES:
                    label = key or "permissions"
                    fail(entry_number, f"job permission {label}: {value} must be read or none")
        use = re.match(r"^(?:-\s+)?uses:\s*(\S.*)$", stripped)
        if use:
            value = use.group(1).strip()
            problem = uses_pin_problem(value)
            if problem:
                fail(number, f"uses: {unquote(value)}: {problem}")
            bare = unquote(value).split("@", 1)[0]
            if bare == "actions/cache" or (
                bare.startswith("actions/cache/") and bare != "actions/cache/restore"
            ):
                fail(number, "only actions/cache/restore is allowed")
            if bare == "actions/checkout":
                start, end = _step_block(lines, i)
                block = "\n".join(lines[start:end])
                if not re.search(r"^\s*persist-credentials:\s*['\"]?false['\"]?\s*$", block, re.M):
                    fail(number, "actions/checkout needs persist-credentials: false")
        image = re.match(r"^(?:-\s+)?image:\s*(\S.*)$", stripped)
        if image and not IMAGE_PIN.match(unquote(image.group(1))):
            fail(number, f"image: {unquote(image.group(1))} is not pinned by sha256 digest")

    for number, message in plain_value_problems(lines):
        fail(number, message)

    if workflow_permissions is None:
        problems.append(f"{name}: workflow-level permissions: {{}} is missing")
    else:
        value = lines[workflow_permissions].split(":", 1)[1].strip()
        if value != "{}":
            fail(workflow_permissions + 1, "workflow-level permissions must be exactly {}")
    return problems


def default_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for directory in DEFAULT_DIRS:
        base = root / directory
        if base.is_dir():
            for pattern in ("*.yml", "*.yaml"):
                found.extend(sorted(base.rglob(pattern)))
    return found


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(__file__).resolve().parents[2]
    files = [Path(a) for a in args] if args else default_files(root)
    if not files:
        print("ERROR: no workflow files found", file=sys.stderr)
        return 2
    failed = False
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"ERROR: cannot read {path}: {exc}", file=sys.stderr)
            return 2
        problems = lint_text(text, str(path))
        for problem in problems:
            print(f"FAIL {problem}")
        if not problems:
            print(f"PASS {path}")
        failed = failed or bool(problems)
    print(f"RESULT: {'FAIL' if failed else 'PASS'}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
