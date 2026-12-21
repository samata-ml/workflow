#!/usr/bin/env python3
"""Check the Developer Certificate of Origin sign-off of every commit in a pull request.

Usage:
  dco_check.py --base <sha> --head <sha> --opener <login> --maintainers <file-or-->
               [--merge-verification <json>]

Run inside a checkout of the PR head with full history. The commit list comes from
`git rev-list <base>..<head>`, never from the capped pulls commits API. A commit is exempt
only when the PR opener is a listed maintainer and the commit's author email belongs to any
listed maintainer. Every other commit needs a final-paragraph trailer
`Signed-off-by: <author name> <<author email>>`. A merge commit is skipped only when the
merge-verification map shows GitHub verified it and `noreply@github.com` committed it.

Prints one `PASS|SKIP|FAIL <short-sha>: <reason>` line per commit, then `RESULT: PASS|FAIL`.
Exit 0 pass, 1 any failure, 2 input error. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

GIT_TIMEOUT = 120
WEB_FLOW_EMAIL = "noreply@github.com"
NUL = "\x00"
COMMIT_FIELDS = 6
SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class InputError(Exception):
    """A usage or input problem (exit code 2)."""


@dataclass(frozen=True)
class Commit:
    sha: str
    parents: tuple[str, ...]
    author_name: str
    author_email: str
    committer_email: str
    message: str


def run_git(*args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError(f"git {' '.join(args[:2])} failed: {exc}") from exc
    if result.returncode != 0:
        raise InputError(f"git {' '.join(args[:2])} failed: {result.stderr.strip()}")
    return result.stdout


def require_commit(sha: str, label: str) -> None:
    try:
        run_git("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
    except InputError as exc:
        raise InputError(f"{label} object {sha} is missing from this checkout") from exc


def parse_maintainers(text: str) -> dict[str, set[str]]:
    """Return {lowercase login: {lowercase emails}}; a malformed line is an input error."""
    maintainers: dict[str, set[str]] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\r")
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(" ")
        if (
            len(parts) < 2
            or any(not part for part in parts)
            or any("@" not in p for p in parts[1:])
        ):
            raise InputError(
                f"MAINTAINERS line {number} is malformed: expected '<login> <email> [<email> ...]'"
            )
        maintainers.setdefault(parts[0].lower(), set()).update(p.lower() for p in parts[1:])
    return maintainers


def load_maintainers(source: str) -> dict[str, set[str]]:
    if source == "-":
        return {}
    try:
        text = Path(source).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read maintainers file {source}: {exc}") from exc
    return parse_maintainers(text)


def load_merge_verification(source: str | None) -> dict[str, dict]:
    if source is None:
        return {}
    try:
        data = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InputError(f"cannot read merge verification {source}: {exc}") from exc
    if not isinstance(data, dict):
        raise InputError("merge verification must be a JSON object")
    return data


def list_commits(base: str, head: str) -> list[Commit]:
    # Git rejects NUL in identities and ref data, so NUL cannot be forged by an author name
    # or email the way U+001F/U+001E can. Every record is exactly COMMIT_FIELDS NUL-terminated
    # fields; anything else is an input error rather than a guess.
    fmt = "%H%x00%P%x00%an%x00%ae%x00%ce%x00%B%x00"
    out = run_git("log", "--no-color", f"--format={fmt}", "--end-of-options", f"{base}..{head}")
    tokens = out.split(NUL)
    if tokens and not tokens[-1].strip():
        tokens.pop()
    if len(tokens) % COMMIT_FIELDS:
        raise InputError("git log output is malformed: unexpected field count")
    commits: list[Commit] = []
    for i in range(0, len(tokens), COMMIT_FIELDS):
        sha, parents, name, email, committer, message = tokens[i : i + COMMIT_FIELDS]
        sha = sha.lstrip("\n")
        parent_list = parents.split()
        if not SHA_RE.fullmatch(sha) or not all(SHA_RE.fullmatch(p) for p in parent_list):
            raise InputError("git log output is malformed: bad commit or parent id")
        commits.append(Commit(sha, tuple(parent_list), name, email, committer, message))
    return commits


def final_paragraph(message: str) -> list[str]:
    lines = message.replace("\r\n", "\n").rstrip().split("\n")
    paragraph: list[str] = []
    for line in reversed(lines):
        if not line.strip():
            break
        paragraph.append(line)
    return list(reversed(paragraph))


def judge(
    commit: Commit,
    opener: str,
    maintainers: dict[str, set[str]],
    merges: dict[str, dict],
) -> tuple[str, str]:
    if len(commit.parents) > 1:
        entry = merges.get(commit.sha)
        if (
            isinstance(entry, dict)
            and entry.get("verified") is True
            and str(entry.get("committer_email", "")).lower() == WEB_FLOW_EMAIL
            and commit.committer_email.lower() == WEB_FLOW_EMAIL
        ):
            return "SKIP", "merge commit verified and committed by GitHub web-flow"
    all_emails = set().union(*maintainers.values()) if maintainers else set()
    if opener.lower() in maintainers and commit.author_email.lower() in all_emails:
        return "SKIP", "exempt: listed maintainer opened the PR and the author email is listed"
    expected = f"Signed-off-by: {commit.author_name} <{commit.author_email}>"
    if expected in final_paragraph(commit.message):
        return "PASS", "sign-off matches the author"
    return "FAIL", f"missing or mismatched trailer; expected final-paragraph line '{expected}'"


def check(
    base: str,
    head: str,
    opener: str,
    maintainers: dict[str, set[str]],
    merges: dict[str, dict],
) -> tuple[list[str], bool]:
    require_commit(base, "base")
    require_commit(head, "head")
    lines: list[str] = []
    failed = False
    for commit in list_commits(base, head):
        verdict, reason = judge(commit, opener, maintainers, merges)
        failed = failed or verdict == "FAIL"
        lines.append(f"{verdict} {commit.sha[:12]}: {reason}")
    return lines, failed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check DCO sign-off for the commits of a pull request."
    )
    parser.add_argument("--base", required=True, help="PR base commit SHA")
    parser.add_argument("--head", required=True, help="PR head commit SHA")
    parser.add_argument(
        "--opener", required=True, help="login of the PR opener from the event payload"
    )
    parser.add_argument(
        "--maintainers",
        required=True,
        help="MAINTAINERS file read from the base SHA, or - for none",
    )
    parser.add_argument("--merge-verification", help="JSON map of merge SHA to verification facts")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        maintainers = load_maintainers(args.maintainers)
        merges = load_merge_verification(args.merge_verification)
        lines, failed = check(args.base, args.head, args.opener, maintainers, merges)
    except InputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    print(f"RESULT: {'FAIL' if failed else 'PASS'}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
