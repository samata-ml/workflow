#!/usr/bin/env python3
"""Static checks on the files a pull request changes: hidden Unicode, immutable pins, zizmor.

Usage:
  static_check.py unicode --base <sha> --head <sha>
  static_check.py pins    --base <sha> --head <sha>
  static_check.py zizmor  --base <sha> --head <sha> [--zizmor <path>] [--timeout <seconds>]

Run inside a checkout of the PR head with full history. Only Git objects are read: the
changed files and added lines come from `git diff <base>...<head>` (three dots, so changes the
base branch made after the PR branched off are not reported), and nothing from the PR is ever
executed. `zizmor` receives copies of the changed workflow files in a temporary directory and
runs as `zizmor --offline --no-config --no-ignores <files>`, so no configuration or ignore
comment the PR adds can silence a finding.

Each prints `PASS|SKIP|FAIL <subject>: <reason>` lines, then `RESULT: PASS|FAIL`.
Exit 0 pass, 1 any failure, 2 input error. Standard library only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lint_workflows  # noqa: E402

GIT_TIMEOUT = 120
ZIZMOR_TIMEOUT = 300
MARKDOWN_ALLOWED = {0x200D, 0xFE0F}


class InputError(Exception):
    """A usage or input problem (exit code 2)."""


def run_git(*args: str) -> bytes:
    try:
        result = subprocess.run(
            ["git", *args], capture_output=True, timeout=GIT_TIMEOUT, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError(f"git {' '.join(args[:2])} failed: {exc}") from exc
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise InputError(f"git {' '.join(args[:2])} failed: {message}")
    return result.stdout


def require_commit(sha: str, label: str) -> None:
    try:
        run_git("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
    except InputError as exc:
        raise InputError(f"{label} object {sha} is missing from this checkout") from exc


def changed_paths(base: str, head: str) -> list[str]:
    """Paths added, copied, modified or renamed (new name) from the merge base, not deleted."""
    require_commit(base, "base")
    require_commit(head, "head")
    out = run_git(
        "diff", "--name-only", "-z", "--no-renames", "--diff-filter=d", f"{base}...{head}", "--"
    )
    return [p.decode("utf-8", errors="surrogateescape") for p in out.split(b"\0") if p]


def blob(head: str, path: str) -> bytes | None:
    try:
        return run_git("cat-file", "blob", f"{head}:{path}")
    except InputError:
        return None


def added_lines(base: str, head: str, path: str) -> list[tuple[int, bytes]]:
    """Return (line number in head, content) for every line the PR adds to `path`."""
    out = run_git(
        "diff",
        "-U0",
        "--no-color",
        "--no-ext-diff",
        "--no-renames",
        "--text",
        f"{base}...{head}",
        "--",
        f":(literal){path}",
    )
    lines: list[tuple[int, bytes]] = []
    number = 0
    in_hunk = False
    for raw in out.split(b"\n"):
        hunk = re.match(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", raw)
        if hunk:
            number = int(hunk.group(1))
            in_hunk = True
            continue
        if not in_hunk or raw.startswith(b"\\"):
            continue
        if raw.startswith(b"+"):
            lines.append((number, raw[1:]))
            number += 1
    return lines


def hidden_character(char: str, markdown: bool) -> str | None:
    """Return a description when `char` is a hidden or control character, else None."""
    code = ord(char)
    if markdown and code in MARKDOWN_ALLOWED:
        return None
    category = unicodedata.category(char)
    if category == "Cc":
        if char in "\t\n\r":
            return None
        return unicodedata.name(char, "control character")
    if category == "Cf":
        return unicodedata.name(char, "format character")
    if 0xE0000 <= code <= 0xE007F:
        return "TAG CHARACTER"
    if 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF:
        return "VARIATION SELECTOR"
    return None


def scan_text(text: str, markdown: bool) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for char in text:
        description = hidden_character(char, markdown)
        if description and char not in seen:
            seen.add(char)
            found.append((f"U+{ord(char):04X}", description))
    return found


def check_unicode(base: str, head: str) -> tuple[list[str], bool]:
    lines: list[str] = []
    failed = False
    scanned = 0
    for path in changed_paths(base, head):
        for code, description in scan_text(path, markdown=False):
            failed = True
            lines.append(f"FAIL {path!a}: path name contains {code} {description}")
        if any(c in "\t\n\r" for c in path):
            failed = True
            lines.append(f"FAIL {path!a}: path name contains a control character")
        content = blob(head, path)
        if content is None:
            lines.append(f"SKIP {path!a}: not a regular blob")
            continue
        if b"\0" in content:
            lines.append(f"SKIP {path!a}: binary file skipped")
            continue
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            lines.append(f"SKIP {path!a}: not valid UTF-8, skipped as binary")
            continue
        scanned += 1
        markdown = path.lower().endswith(".md")
        for number, raw in added_lines(base, head, path):
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                lines.append(f"SKIP {path!a}:{number}: not valid UTF-8")
                continue
            for code, description in scan_text(text, markdown):
                failed = True
                lines.append(f"FAIL {path!a}:{number}: added line contains {code} {description}")
    if not failed:
        lines.append(f"PASS unicode: {scanned} changed text file(s) scanned")
    return lines, failed


def is_workflow_path(path: str) -> bool:
    parts = PurePosixPath(path).parts
    name = parts[-1] if parts else ""
    if name in {"action.yml", "action.yaml"}:
        return True
    return (
        len(parts) >= 3
        and parts[-2] == "workflows"
        and parts[-3] == ".github"
        and name.endswith((".yml", ".yaml"))
    )


def pin_problems(text: str) -> list[tuple[int, str]]:
    problems: list[tuple[int, str]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = lint_workflows.strip_comment(raw).strip()
        use = re.match(r"^(?:-\s+)?uses:\s*(\S.*)$", line)
        if use:
            value = use.group(1).strip()
            problem = lint_workflows.uses_pin_problem(value)
            if problem:
                problems.append((number, f"uses: {lint_workflows.unquote(value)}: {problem}"))
        image = re.match(r"^(?:-\s+)?image:\s*(\S.*)$", line)
        if image:
            value = lint_workflows.unquote(image.group(1))
            if not lint_workflows.IMAGE_PIN.match(value):
                problems.append((number, f"image: {value} is not pinned by sha256 digest"))
    return problems


def check_pins(base: str, head: str) -> tuple[list[str], bool]:
    lines: list[str] = []
    failed = False
    checked = 0
    for path in changed_paths(base, head):
        if not is_workflow_path(path):
            continue
        content = blob(head, path)
        if content is None:
            continue
        checked += 1
        text = content.decode("utf-8", errors="replace")
        for number, problem in pin_problems(text):
            failed = True
            lines.append(f"FAIL {path!a}:{number}: {problem}")
    if not failed:
        lines.append(f"PASS pins: {checked} changed workflow file(s) checked")
    return lines, failed


def check_zizmor(base: str, head: str, executable: str, timeout: int) -> tuple[list[str], bool]:
    paths = [p for p in changed_paths(base, head) if is_workflow_path(p)]
    if not paths:
        return ["PASS zizmor: no workflow files changed"], False
    with tempfile.TemporaryDirectory(prefix="zizmor-") as tmp:
        root = Path(tmp)
        for path in paths:
            content = blob(head, path)
            if content is None:
                continue
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        command = [executable, "--offline", "--no-config", "--no-ignores", *paths]
        try:
            result = subprocess.run(
                command, cwd=root, capture_output=True, text=True, timeout=timeout, check=False
            )
        except FileNotFoundError:
            return [f"FAIL zizmor: executable {executable} not found"], True
        except subprocess.TimeoutExpired:
            return [f"FAIL zizmor: timed out after {timeout} s"], True
        except OSError as exc:
            return [f"FAIL zizmor: could not start {executable}: {exc}"], True
    output = (result.stdout + result.stderr).strip().splitlines()
    tail = [f"  {line}" for line in output[-40:]]
    if result.returncode != 0:
        return [f"FAIL zizmor: exited with status {result.returncode}", *tail], True
    return [f"PASS zizmor: {len(paths)} changed workflow file(s) clean"], False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Static checks on the files a pull request changes."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("unicode", "pins", "zizmor"):
        p = sub.add_parser(name)
        p.add_argument("--base", required=True, help="PR base commit SHA")
        p.add_argument("--head", required=True, help="PR head commit SHA")
        if name == "zizmor":
            p.add_argument(
                "--zizmor", default="zizmor", help="zizmor executable (default: PATH lookup)"
            )
            p.add_argument("--timeout", type=int, default=ZIZMOR_TIMEOUT, help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "unicode":
            lines, failed = check_unicode(args.base, args.head)
        elif args.command == "pins":
            lines, failed = check_pins(args.base, args.head)
        else:
            lines, failed = check_zizmor(args.base, args.head, args.zizmor, args.timeout)
    except InputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    print(f"RESULT: {'FAIL' if failed else 'PASS'}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
