"""Parser for the merge-evidence grammar (standard library only).

The evidence is the final paragraph of a merge commit message, one `Key: value` per line, in
this order (`Review` and `Check` repeat):

    PR-Evidence: v1
    Repository: <owner>/<repo>
    Pull-Request: <number>
    Issue: #<number> | none
    Plan: <repository-relative plan path> <verified hash> | none
    Base: <40 hex>
    Head: <40 hex>
    Governance-Pin: <40 hex> | not yet adopted
    Review: <agent product> (<model>) at <40 hex>
    Code-Owner-Review: approved by <login> | bypassed by <login>: <reason> | not required
    Check: <name> PASS <url> | <name> FAIL <url> | <name> NOT RUN: <reason>

Importing this module performs no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HEX40 = re.compile(r"^[0-9a-f]{40}$")
HASH = re.compile(r"^sha256:[0-9a-f]{64}$")
REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?$")
REVIEW = re.compile(r"^(?P<agent>\S.*?) \((?P<model>[^()]+)\) at (?P<sha>[0-9a-f]{40})$")
NOT_RUN_SEPARATOR = " NOT RUN: "

SINGLE_KEYS = (
    "PR-Evidence",
    "Repository",
    "Pull-Request",
    "Issue",
    "Plan",
    "Base",
    "Head",
    "Governance-Pin",
)


class EvidenceError(ValueError):
    """The text does not follow the merge-evidence grammar."""


@dataclass(frozen=True)
class Review:
    agent: str
    model: str
    sha: str


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # PASS, FAIL or NOT RUN
    detail: str  # URL, or the reason for NOT RUN


@dataclass
class Evidence:
    repository: str
    pull_request: int
    issue: str | None
    plan_path: str | None
    plan_hash: str | None
    base: str
    head: str
    governance_pin: str | None  # None means "not yet adopted"
    reviews: list[Review] = field(default_factory=list)
    code_owner_review: tuple[str, str, str] = ("not required", "", "")  # (kind, login, reason)
    checks: list[Check] = field(default_factory=list)


def final_paragraph(text: str) -> list[str]:
    """Return the lines of the last blank-line-separated paragraph of `text`."""
    lines = text.replace("\r\n", "\n").rstrip().split("\n")
    paragraph: list[str] = []
    for line in reversed(lines):
        if not line.strip():
            break
        paragraph.append(line)
    return list(reversed(paragraph))


def parse_check(value: str) -> Check:
    value = value.strip()
    if NOT_RUN_SEPARATOR in value:
        name, _, reason = value.partition(NOT_RUN_SEPARATOR)
        name, reason = name.strip(), reason.strip()
        if not name:
            raise EvidenceError("Check: NOT RUN row has no name")
        if not reason:
            raise EvidenceError(f"Check: {name} NOT RUN needs a reason")
        return Check(name, "NOT RUN", reason)
    parts = value.split(" ")
    if len(parts) < 3:
        raise EvidenceError(
            f"Check: {value!r} must be '<name> PASS|FAIL <url>' or '<name> NOT RUN: <reason>'"
        )
    url, status = parts[-1], parts[-2]
    name = " ".join(parts[:-2]).strip()
    if status not in {"PASS", "FAIL"}:
        raise EvidenceError(f"Check: {value!r} has status {status!r}, expected PASS or FAIL")
    if not name:
        raise EvidenceError(f"Check: {value!r} has no name")
    if not url:
        raise EvidenceError(f"Check: {value!r} has no URL")
    return Check(name, status, url)


def parse_code_owner_review(value: str) -> tuple[str, str, str]:
    value = value.strip()
    if value == "not required":
        return ("not required", "", "")
    if value.startswith("approved by "):
        login = value[len("approved by ") :].strip()
        if not LOGIN.match(login):
            raise EvidenceError(f"Code-Owner-Review: invalid login {login!r}")
        return ("approved", login, "")
    if value.startswith("bypassed by "):
        rest = value[len("bypassed by ") :]
        login, sep, reason = rest.partition(":")
        login, reason = login.strip(), reason.strip()
        if not sep or not reason:
            raise EvidenceError("Code-Owner-Review: bypassed by <login>: <reason> needs a reason")
        if not LOGIN.match(login):
            raise EvidenceError(f"Code-Owner-Review: invalid login {login!r}")
        return ("bypassed", login, reason)
    raise EvidenceError(f"Code-Owner-Review: unrecognised value {value!r}")


def split_line(line: str) -> tuple[str, str]:
    key, sep, value = line.partition(": ")
    if not sep or not key or key != key.strip() or "  " in key:
        raise EvidenceError(f"line {line!r} is not 'Key: value'")
    return key, value


def parse(text: str) -> Evidence:
    """Parse the final paragraph of `text`; raise EvidenceError on any deviation."""
    lines = final_paragraph(text)
    if not lines:
        raise EvidenceError("no evidence paragraph")
    pairs = [split_line(line) for line in lines]
    index = 0

    def take(expected: str) -> str:
        nonlocal index
        if index >= len(pairs) or pairs[index][0] != expected:
            found = pairs[index][0] if index < len(pairs) else "end of evidence"
            raise EvidenceError(f"expected {expected!r} at line {index + 1}, found {found!r}")
        value = pairs[index][1]
        index += 1
        return value

    if take("PR-Evidence") != "v1":
        raise EvidenceError("PR-Evidence must be v1")
    repository = take("Repository")
    if not REPOSITORY.match(repository):
        raise EvidenceError(f"Repository {repository!r} is not <owner>/<repo>")
    number = take("Pull-Request")
    if not re.fullmatch(r"[1-9]\d*", number):
        raise EvidenceError(f"Pull-Request {number!r} is not a number")
    issue = take("Issue")
    if issue != "none" and not re.fullmatch(r"#[1-9]\d*", issue):
        raise EvidenceError(f"Issue {issue!r} is not #<number> or none")
    plan = take("Plan")
    plan_path = plan_hash = None
    if plan != "none":
        parts = plan.split(" ")
        if len(parts) != 2 or not parts[0] or not HASH.match(parts[1]):
            raise EvidenceError("Plan must be '<path> sha256:<64 hex>' or none")
        plan_path, plan_hash = parts
    base = take("Base")
    head = take("Head")
    for label, sha in (("Base", base), ("Head", head)):
        if not HEX40.match(sha):
            raise EvidenceError(f"{label} {sha!r} is not 40 lowercase hex")
    pin = take("Governance-Pin")
    if pin != "not yet adopted" and not HEX40.match(pin):
        raise EvidenceError(f"Governance-Pin {pin!r} is not 40 hex or 'not yet adopted'")
    reviews: list[Review] = []
    while index < len(pairs) and pairs[index][0] == "Review":
        value = take("Review")
        match = REVIEW.match(value)
        if not match:
            raise EvidenceError(f"Review {value!r} is not '<agent> (<model>) at <40 hex>'")
        reviews.append(Review(match["agent"], match["model"], match["sha"]))
    if not reviews:
        raise EvidenceError("at least one Review line is required")
    owner = parse_code_owner_review(take("Code-Owner-Review"))
    checks: list[Check] = []
    while index < len(pairs) and pairs[index][0] == "Check":
        checks.append(parse_check(take("Check")))
    if not checks:
        raise EvidenceError("at least one Check line is required")
    if index != len(pairs):
        raise EvidenceError(f"unexpected line {index + 1}: {pairs[index][0]!r}")
    return Evidence(
        repository=repository,
        pull_request=int(number),
        issue=None if issue == "none" else issue,
        plan_path=plan_path,
        plan_hash=plan_hash,
        base=base,
        head=head,
        governance_pin=None if pin == "not yet adopted" else pin,
        reviews=reviews,
        code_owner_review=owner,
        checks=checks,
    )
