#!/usr/bin/env python3
"""Verify merge evidence offline from local Git objects (standard library only).

Usage:
  verify_merge.py candidate --base <sha> --head <sha> --evidence <file>
  verify_merge.py merge <sha> [--ref <ref>]
  verify_merge.py history --since <sha> [--ref <ref>]

`candidate` checks evidence before merging. `merge` checks one merge commit, which must be on
the first-parent history of `--ref` (default `main`). `history` checks every first-parent commit
after the activation commit `--since`, which is the bootstrap exception. Nothing touches the
network. Git 2.38 or later is required, for `git merge-tree --write-tree`.

Each prints `PASS|FAIL <check>: <detail>` lines (and `WARN scope: ...`), then
`RESULT: PASS|FAIL`. Exit 0 pass, 1 verification failure, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import dco_check  # noqa: E402
import evidence as evidence_grammar  # noqa: E402

GIT_TIMEOUT = 120
MIN_GIT = (2, 38)
SKILLS = HERE.parents[1] / "global-skills"
PLAN_EXEMPT = {"specification/plans/README.md"}


class InputError(Exception):
    """A usage or input problem (exit code 2)."""


@dataclass
class Report:
    lines: list[tuple[str, str, str]] = field(default_factory=list)

    def add(self, status: str, check: str, detail: str) -> None:
        self.lines.append((status, check, detail))

    @property
    def failed(self) -> bool:
        return any(status == "FAIL" for status, _, _ in self.lines)


def git(*args: str, ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(
            ["git", *args], capture_output=True, timeout=GIT_TIMEOUT, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError(f"git {' '.join(args[:2])} failed: {exc}") from exc
    if result.returncode not in ok:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise InputError(f"git {' '.join(args[:2])} failed: {message}")
    return result


def git_text(*args: str) -> str:
    return git(*args).stdout.decode("utf-8", errors="replace")


def check_git_version() -> None:
    text = git_text("version")
    match = re.search(r"(\d+)\.(\d+)", text)
    if not match or (int(match[1]), int(match[2])) < MIN_GIT:
        raise InputError(
            f"Git {MIN_GIT[0]}.{MIN_GIT[1]} or later is required (found: {text.strip()})"
        )


def resolve(rev: str, label: str) -> str:
    result = git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", ok=(0, 1))
    if result.returncode != 0:
        raise InputError(f"unknown {label} object: {rev}")
    return result.stdout.decode().strip()


def read_at(rev: str, path: str) -> str | None:
    """Return the text of `path` at `rev`, or None when the file does not exist there."""
    probe = git("cat-file", "-e", f"{rev}:{path}", ok=(0, 128))
    if probe.returncode != 0:
        return None
    return git("show", f"{rev}:{path}").stdout.decode("utf-8", errors="replace")


def is_ancestor(ancestor: str, descendant: str) -> bool:
    return git("merge-base", "--is-ancestor", ancestor, descendant, ok=(0, 1)).returncode == 0


def parents_of(sha: str) -> list[str]:
    return git_text("rev-list", "--parents", "-n", "1", sha).split()[1:]


def tree_of(sha: str) -> str:
    return git_text("rev-parse", f"{sha}^{{tree}}").strip()


# --- CODEOWNERS -----------------------------------------------------------------------------


def codeowners_regex(pattern: str) -> re.Pattern[str]:
    directory = pattern.endswith("/")
    body = pattern.rstrip("/") if directory else pattern
    anchored = body.startswith("/") or "/" in body
    body = body.lstrip("/")
    out: list[str] = []
    i = 0
    while i < len(body):
        if body.startswith("**/", i) and (i == 0 or body[i - 1] == "/"):
            out.append("(?:.*/)?")
            i += 3
        elif body.startswith("/**", i) and i + 3 == len(body):
            out.append("/.*")
            i += 3
        elif body.startswith("**", i):
            out.append(".*")
            i += 2
        elif body[i] == "*":
            out.append("[^/]*")
            i += 1
        elif body[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(body[i]))
            i += 1
    prefix = "^" if anchored else "^(?:.*/)?"
    suffix = "/.*$" if directory else "(?:/.*)?$"
    return re.compile(prefix + "".join(out) + suffix)


def parse_codeowners(text: str) -> list[tuple[re.Pattern[str], list[str]]]:
    rules: list[tuple[re.Pattern[str], list[str]]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        tokens = line.split()
        owners: list[str] = []
        for token in tokens[1:]:
            if token.startswith("#"):
                break
            owners.append(token)
        rules.append((codeowners_regex(tokens[0]), owners))
    return rules


def code_owned(path: str, rules: list[tuple[re.Pattern[str], list[str]]]) -> bool:
    owned = False
    for regex, owners in rules:
        if regex.match(path):
            owned = bool(owners)  # the last matching line wins; no owners leaves it unowned
    return owned


def codeowners_at(rev: str) -> list[tuple[re.Pattern[str], list[str]]]:
    for location in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"):
        text = read_at(rev, location)
        if text is not None:
            return parse_codeowners(text)
    return []


# --- plan scope ------------------------------------------------------------------------------


def load_plan_modules():
    for name in ("create-plan", "verify-plan", "verify-implementation", "implement"):
        directory = SKILLS / name / "scripts"
        if not directory.is_dir():
            raise InputError(f"plan checks need {directory}, which is missing")
        sys.path.insert(0, str(directory))
    loaded = {}
    for key, relative in (
        ("fix_provenance", "verify-implementation/scripts/fix_provenance.py"),
        ("plan_structure", "verify-plan/scripts/plan_structure.py"),
        ("task_gate", "implement/scripts/task_gate.py"),
    ):
        spec = importlib.util.spec_from_file_location(f"verify_merge_{key}", SKILLS / relative)
        if spec is None or spec.loader is None:
            raise InputError(f"cannot load {relative}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        loaded[key] = module
    return loaded


# --- verification ----------------------------------------------------------------------------


def check_required(report: Report, ev: evidence_grammar.Evidence) -> None:
    text = read_at(ev.base, ".github/pr-evidence.json")
    if text is None:
        report.add("FAIL", "required-checks", ".github/pr-evidence.json is missing at Base")
        return
    try:
        data = json.loads(text)
        required, optional = data["required_checks"], data["optional_checks"]
        valid = (
            data.get("version") == 1
            and isinstance(required, list)
            and isinstance(optional, list)
            and all(isinstance(n, str) and n for n in [*required, *optional])
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        valid = False
    if not valid:
        report.add("FAIL", "required-checks", ".github/pr-evidence.json is malformed at Base")
        return
    problems: list[str] = []
    rows: dict[str, evidence_grammar.Check] = {}
    for row in ev.checks:
        name = row.name.strip()
        if name in rows:
            problems.append(f"duplicate row {name!r}")
        rows[name] = row
    for name, row in rows.items():
        if name in required:
            if row.status != "PASS":
                problems.append(f"required check {name!r} is {row.status}")
        elif name in optional:
            if row.status == "FAIL":
                problems.append(f"optional check {name!r} is FAIL")
        else:
            problems.append(f"unlisted check {name!r}")
    for name in required:
        if name not in rows:
            problems.append(f"required check {name!r} has no row")
    if problems:
        report.add("FAIL", "required-checks", "; ".join(problems))
    else:
        report.add(
            "PASS", "required-checks", f"{len(rows)} row(s) match .github/pr-evidence.json at Base"
        )


def check_governance(report: Report, ev: evidence_grammar.Evidence) -> None:
    text = read_at(ev.head, "governance.lock.json")
    if text is None:
        if ev.governance_pin is None:
            report.add("PASS", "governance-pin", "no governance.lock.json at Head; not yet adopted")
        else:
            report.add(
                "FAIL",
                "governance-pin",
                "Governance-Pin is set but Head has no governance.lock.json",
            )
        return
    try:
        commit = json.loads(text)["commit"]
    except (ValueError, KeyError, TypeError):
        report.add("FAIL", "governance-pin", "governance.lock.json has no readable commit field")
        return
    if ev.governance_pin == commit:
        report.add("PASS", "governance-pin", f"matches governance.lock.json commit {commit[:12]}")
    else:
        shown = ev.governance_pin or "not yet adopted"
        report.add(
            "FAIL", "governance-pin", f"Governance-Pin {shown} differs from lock commit {commit}"
        )


def check_code_owner_review(report: Report, ev: evidence_grammar.Evidence) -> None:
    kind, login, _ = ev.code_owner_review
    maintainers_text = read_at(ev.base, ".github/MAINTAINERS")
    if kind in {"approved", "bypassed"}:
        if maintainers_text is None:
            report.add(
                "FAIL",
                "code-owner-review",
                f"{kind} by {login} but .github/MAINTAINERS is missing at Base",
            )
            return
        try:
            maintainers = dco_check.parse_maintainers(maintainers_text)
        except dco_check.InputError as exc:
            report.add("FAIL", "code-owner-review", f".github/MAINTAINERS at Base: {exc}")
            return
        if login.lower() in maintainers:
            report.add("PASS", "code-owner-review", f"{kind} by listed maintainer {login}")
        else:
            report.add(
                "FAIL", "code-owner-review", f"{login} is not listed in .github/MAINTAINERS at Base"
            )
        return
    rules = codeowners_at(ev.base)
    changed = [
        p
        for p in git_text("diff", "--name-only", "-z", "--no-renames", ev.base, ev.head).split("\0")
        if p
    ]
    owned = [p for p in changed if code_owned(p, rules)]
    if owned:
        report.add(
            "FAIL",
            "code-owner-review",
            f"'not required' but code-owned path(s) changed: {', '.join(owned[:5])}",
        )
    else:
        report.add("PASS", "code-owner-review", "not required: no code-owned path changed")


INDEX_PATH = "specification/plans/README.md"


def conflicted_paths(output: str) -> tuple[str, list[str]]:
    """The tree OID and conflicted paths from `git merge-tree --write-tree --name-only`."""
    lines = output.split("\n")
    paths = []
    for line in lines[1:]:
        if not line:
            break
        paths.append(line)
    return lines[0], paths


def index_reconciles(modules, output: str, sha: str, parents: list[str], plan_path: str) -> bool:
    """True when SHA is the merge of PARENTS with only the plan index conflicted and reconciled."""
    tree, paths = conflicted_paths(output)
    if paths != [INDEX_PATH] or not tree:
        return False
    if git_text("diff-tree", "--name-only", "-r", "-z", tree, tree_of(sha)).split("\0")[:-1] != [
        INDEX_PATH
    ]:
        return False
    bases = git_text("merge-base", "--all", *parents).split()
    if len(bases) != 1:
        return False
    main_text, plan_text, base_text = (
        read_at(parents[1], INDEX_PATH),
        read_at(parents[0], INDEX_PATH),
        read_at(bases[0], INDEX_PATH),
    )
    committed = read_at(sha, INDEX_PATH)
    if None in (main_text, plan_text, base_text, committed):
        return False
    try:
        import plan_index

        return plan_index.reconcile(main_text, plan_text, base_text, plan_path) == committed
    except ValueError:
        return False


def conflict_subject(modules, plan_text: str, sha: str, pattern) -> str | None:
    """The R ID of a `{slug} R{n}:` merge commit for a main-conflict entry, else None."""
    subject = git_text("log", "-1", "--format=%s", sha).strip()
    if not pattern.match(subject):
        return None
    found = re.match(r"^\S+ (R[1-9]\d*):", subject)
    if not found or found.group(1) not in modules["task_gate"].main_conflict_entries(plan_text):
        return None
    return found.group(1)


def conflict_resolution(
    report: Report, modules, plan_text: str, sha: str, rid: str, output: str, exempt: set[str]
) -> bool:
    """Judge a reviewed main-conflict merge; return False when a path breaks the scope rules.

    The caller has checked the subject, the R entry and the second parent. Every path where the
    commit differs from the merge-tree result must pass the group scope: the paths of every
    main-conflict entry, less the plan-wide Must not touch. Other paths only warn.
    """
    short = sha[:12]
    tree, _ = conflicted_paths(output)
    group = set(modules["task_gate"].main_conflict_entries(plan_text).values())
    try:
        _, deny = modules["plan_structure"].scope_rules(plan_text, rid)
    except ValueError as exc:
        report.add("FAIL", "scope", f"{short} {rid}: {exc}")
        return False
    path_matches = modules["task_gate"].path_matches
    differing = [
        p
        for p in git_text("diff-tree", "--name-only", "-r", "-z", tree, tree_of(sha)).split("\0")
        if p
    ]
    ok = True
    for path in differing:
        denied = next((e for e in deny if path_matches(path, e)), None)
        if denied is not None:
            report.add("FAIL", "scope", f"{short} {rid}: {path} matches Must not touch `{denied}`")
            ok = False
        elif path not in exempt and not any(path_matches(path, e) for e in group):
            report.add("WARN", "scope", f"{path} outside Likely files ({short} {rid})")
    report.add("PASS", "update-merge", f"{short} resolves conflicts under {rid}")
    return ok


def check_plan(report: Report, ev: evidence_grammar.Evidence) -> None:
    assert ev.plan_path and ev.plan_hash
    plan_text = read_at(ev.head, ev.plan_path)
    if plan_text is None:
        report.add("FAIL", "plan", f"{ev.plan_path} is missing at Head")
        return
    found = re.search(r"^\*\*Verified hash:\*\*\s*(\S+)", plan_text, re.M)
    if not found or found.group(1) != ev.plan_hash:
        shown = found.group(1) if found else "none"
        report.add(
            "FAIL", "plan", f"plan carries Verified hash {shown}, evidence says {ev.plan_hash}"
        )
        return
    report.add("PASS", "plan", f"{ev.plan_path} carries the recorded Verified hash")
    modules = load_plan_modules()
    pattern = modules["fix_provenance"].subject_pattern(PurePosixPath(ev.plan_path).stem)
    sidecar = (
        PurePosixPath(ev.plan_path).parent / "history" / PurePosixPath(ev.plan_path).name
    ).as_posix()
    exempt = {ev.plan_path, sidecar, *PLAN_EXEMPT}
    commits = [
        line.split()
        for line in git_text(
            "rev-list", "--reverse", "--parents", f"{ev.base}..{ev.head}"
        ).splitlines()
    ]
    update_ok = subject_ok = scope_ok = True
    for sha, *parents in commits:
        short = sha[:12]
        if len(parents) > 2:
            report.add("FAIL", "update-merge", f"{short} has more than two parents")
            update_ok = False
        elif len(parents) == 2:
            if not is_ancestor(parents[1], ev.base):
                report.add(
                    "FAIL",
                    "update-merge",
                    f"{short} merges a second parent that is not reachable from Base",
                )
                update_ok = False
                continue
            merged = git(
                "merge-tree", "--write-tree", "--name-only", parents[0], parents[1], ok=(0, 1)
            )
            expected = merged.stdout.decode().splitlines()[0] if merged.returncode == 0 else ""
            if merged.returncode == 1 and index_reconciles(
                modules, merged.stdout.decode(), sha, parents, ev.plan_path
            ):
                report.add("PASS", "update-merge", f"{short} reconciles {INDEX_PATH}")
            elif merged.returncode == 1 and (
                rid := conflict_subject(modules, plan_text, sha, pattern)
            ):
                outcome = conflict_resolution(
                    report, modules, plan_text, sha, rid, merged.stdout.decode(), exempt
                )
                scope_ok = scope_ok and outcome
            elif not expected or expected != tree_of(sha):
                report.add(
                    "FAIL",
                    "update-merge",
                    f"{short} is not a clean merge of its parents (conflict resolution or extra change)",
                )
                update_ok = False
        else:
            subject = git_text("log", "-1", "--format=%s", sha).strip()
            if not pattern.match(subject):
                report.add(
                    "FAIL",
                    "subject",
                    f"{short} subject {subject!r} does not match the plan grammar",
                )
                subject_ok = False
                continue
            task = re.match(r"^\S+ ([TR][1-9]\d*):", subject)
            if not task:
                continue
            tid = task.group(1)
            try:
                likely, deny = modules["plan_structure"].scope_rules(plan_text, tid)
            except ValueError as exc:
                report.add("FAIL", "scope", f"{short} {tid}: {exc}")
                scope_ok = False
                continue
            path_matches = modules["task_gate"].path_matches
            paths = [
                p
                for p in git_text(
                    "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "-z", sha
                ).split("\0")
                if p
            ]
            for path in paths:
                denied = next((e for e in deny if path_matches(path, e)), None)
                if denied is not None:
                    report.add(
                        "FAIL", "scope", f"{short} {tid}: {path} matches Must not touch `{denied}`"
                    )
                    scope_ok = False
                elif path not in exempt and not any(path_matches(path, e) for e in likely):
                    report.add("WARN", "scope", f"{path} outside Likely files ({short} {tid})")
    if update_ok:
        report.add("PASS", "update-merge", "every merge in Base..Head is a clean update merge")
    if subject_ok:
        report.add("PASS", "subject", "single-parent commit subjects match the plan grammar")
    if scope_ok:
        report.add("PASS", "scope", "no commit touches a Must not touch path")


def verify_evidence(
    report: Report, ev: evidence_grammar.Evidence, base: str, head: str, merge: str | None, ref: str
) -> None:
    if ev.base == base and ev.head == head:
        report.add("PASS", "base-head", "Base and Head match")
    else:
        report.add(
            "FAIL",
            "base-head",
            f"Base/Head {ev.base[:12]}/{ev.head[:12]} differ from {base[:12]}/{head[:12]}",
        )
        return  # every later rule reads Git objects at the recorded Base and Head
    if is_ancestor(base, head):
        report.add("PASS", "up-to-date", "Base is an ancestor of Head")
    else:
        report.add(
            "FAIL", "up-to-date", "Base is not an ancestor of Head; the branch is not up to date"
        )
    if merge is not None:
        parents = parents_of(merge)
        if len(parents) != 2:
            report.add(
                "FAIL", "merge-shape", f"merge has {len(parents)} parent(s), expected exactly two"
            )
        elif tree_of(merge) != tree_of(head):
            report.add("FAIL", "merge-tree", "merge tree differs from Head tree")
        else:
            report.add("PASS", "merge-shape", "two parents and the merge tree equals the Head tree")
        first_parent = git_text("rev-list", "--first-parent", ref).split()
        if merge in first_parent:
            report.add("PASS", "first-parent", f"on first-parent history of {ref}")
        else:
            report.add("FAIL", "first-parent", f"not on first-parent history of {ref}")
    stale = [r for r in ev.reviews if r.sha != head]
    if stale:
        report.add("FAIL", "review", f"stale review at {stale[0].sha[:12]}; Head is {head[:12]}")
    else:
        report.add("PASS", "review", f"{len(ev.reviews)} review(s) at Head")
    check_required(report, ev)
    check_governance(report, ev)
    check_code_owner_review(report, ev)
    if ev.plan_path:
        check_plan(report, ev)


def parse_or_fail(report: Report, text: str) -> evidence_grammar.Evidence | None:
    try:
        ev = evidence_grammar.parse(text)
    except evidence_grammar.EvidenceError as exc:
        report.add("FAIL", "evidence", str(exc))
        return None
    report.add("PASS", "evidence", "grammar valid")
    return ev


def run_candidate(base: str, head: str, evidence_file: str) -> Report:
    base, head = resolve(base, "base"), resolve(head, "head")
    try:
        text = Path(evidence_file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read evidence file {evidence_file}: {exc}") from exc
    report = Report()
    ev = parse_or_fail(report, text)
    if ev:
        verify_evidence(report, ev, base, head, None, "")
    return report


def run_merge(sha: str, ref: str, report: Report | None = None) -> Report:
    report = report or Report()
    sha = resolve(sha, "merge")
    resolve(ref, "ref")
    parents = parents_of(sha)
    if len(parents) != 2:
        report.add(
            "FAIL", "merge-shape", f"{sha[:12]} has {len(parents)} parent(s), expected exactly two"
        )
        return report
    ev = parse_or_fail(report, git_text("log", "-1", "--format=%B", sha))
    if ev:
        verify_evidence(report, ev, parents[0], parents[1], sha, ref)
    return report


def run_history(since: str, ref: str) -> Report:
    since, tip = resolve(since, "activation"), resolve(ref, "ref")
    report = Report()
    chain = git_text("rev-list", "--first-parent", tip).split()
    if since not in chain:
        report.add("FAIL", "activation", f"{since[:12]} is not on first-parent history of {ref}")
        return report
    commits = git_text("rev-list", "--first-parent", "--reverse", f"{since}..{tip}").split()
    for sha in commits:
        sub = Report()
        if len(parents_of(sha)) != 2:
            sub.add(
                "FAIL",
                "history",
                "not a merge commit carrying evidence (direct push or rewritten history)",
            )
        else:
            run_merge(sha, ref, sub)
        for status, check, detail in sub.lines:
            if status != "PASS":
                report.add(status, check, f"{sha[:12]}: {detail}")
        if not sub.failed:
            report.add("PASS", "merge", f"{sha[:12]}: all checks passed")
    if not commits:
        report.add("PASS", "history", f"no commits after {since[:12]}")
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify merge evidence offline from local Git objects."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    cand = sub.add_parser("candidate", help="check evidence before merging")
    cand.add_argument("--base", required=True)
    cand.add_argument("--head", required=True)
    cand.add_argument(
        "--evidence", required=True, help="file whose final paragraph is the evidence"
    )
    merge = sub.add_parser("merge", help="check one merge commit")
    merge.add_argument("sha")
    merge.add_argument("--ref", default="main")
    hist = sub.add_parser(
        "history", help="check every first-parent commit after the activation commit"
    )
    hist.add_argument("--since", required=True, help="activation commit (bootstrap exception)")
    hist.add_argument("--ref", default="main")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        check_git_version()
        if args.command == "candidate":
            report = run_candidate(args.base, args.head, args.evidence)
        elif args.command == "merge":
            report = run_merge(args.sha, args.ref)
        else:
            report = run_history(args.since, args.ref)
    except InputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    for status, check, detail in report.lines:
        print(f"{status} {check}: {detail}")
    print(f"RESULT: {'FAIL' if report.failed else 'PASS'}")
    return int(report.failed)


if __name__ == "__main__":
    sys.exit(main())
