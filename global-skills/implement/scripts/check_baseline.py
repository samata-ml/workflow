#!/usr/bin/env python3
"""Strict Bun JUnit baseline comparison for consumer repositories.

Runs the full Bun test suite once with a temporary JUnit report, then compares the
structured failing set with the optional reviewed `.test-baseline.json` allowance list.
There is deliberately no command, shell, filter or partial-run option.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import posixpath
import re
import subprocess
import sys
import tempfile
from typing import Callable
import xml.etree.ElementTree as ET

BASELINE_FILE = ".test-baseline.json"
SYNTHETIC_NAMES = {"(unhandled error)", "(worker crashed)", "(aborted)", "(interrupted)"}
IGNORED_CHILDREN = {"system-out", "system-err", "properties"}
STATES = {"failure", "error", "skipped"}

Identity = tuple[str, tuple[str, ...], str]


class RunnerError(Exception):
    """The runner, report or baseline cannot be trusted; never maskable by an allowance."""


def describe(identity: Identity) -> str:
    file, suite, name = identity
    return " > ".join([file, *suite, name])


def normalise_file(value: str, root: Path, *, allow_absolute: bool) -> str:
    text = value.strip().replace("\\", "/")
    if not text:
        raise RunnerError("empty file path")
    if text.startswith("/") or re.match(r"^[A-Za-z]:/", text):
        if not allow_absolute:
            raise RunnerError(f"absolute file path not allowed: {value}")
        try:
            text = Path(text).resolve().relative_to(root.resolve()).as_posix()
        except ValueError as exc:
            raise RunnerError(f"file path escapes the repository: {value}") from exc
    result = posixpath.normpath(text)
    if result in {".", ""} or result == ".." or result.startswith("../"):
        raise RunnerError(f"file path escapes the repository: {value}")
    return result


def load_baseline(root: Path) -> set[Identity]:
    path = root / BASELINE_FILE
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RunnerError(f"{BASELINE_FILE} is unreadable or malformed JSON: {exc}") from exc
    if not isinstance(data, dict) or set(data) != {"version", "allowedFailures"}:
        raise RunnerError(f"{BASELINE_FILE} must contain exactly 'version' and 'allowedFailures'")
    if data["version"] != 1 or isinstance(data["version"], bool):
        raise RunnerError(f"{BASELINE_FILE} version must be 1")
    if not isinstance(data["allowedFailures"], list):
        raise RunnerError(f"{BASELINE_FILE} allowedFailures must be an array")
    allowed: set[Identity] = set()
    for entry in data["allowedFailures"]:
        if not isinstance(entry, dict) or set(entry) != {"file", "suite", "name"}:
            raise RunnerError("each allowance must contain exactly 'file', 'suite' and 'name'")
        file, suite, name = entry["file"], entry["suite"], entry["name"]
        if not isinstance(file, str) or not isinstance(name, str) or not name.strip():
            raise RunnerError("allowance file and name must be nonempty strings")
        if not isinstance(suite, list) or not all(
            isinstance(part, str) and part.strip() for part in suite
        ):
            raise RunnerError("allowance suite must be an array of nonempty strings")
        identity = (normalise_file(file, root, allow_absolute=False), tuple(suite), name)
        if identity in allowed:
            raise RunnerError(f"duplicate allowance: {describe(identity)}")
        allowed.add(identity)
    return allowed


def resolve_file(case: ET.Element, ancestors: list[ET.Element], root: Path) -> str:
    raw = case.get("file")
    if not raw:
        raw = next((suite.get("file") for suite in reversed(ancestors) if suite.get("file")), None)
    if not raw:
        raise RunnerError(f"testcase '{case.get('name')}' has no file")
    return normalise_file(raw, root, allow_absolute=True)


def parse_report(path: Path, root: Path) -> tuple[dict[Identity, str], list[str]]:
    """Return (identity -> passed|failed|skipped, runner-error messages)."""
    try:
        tree = ET.parse(path)
    except (OSError, ET.ParseError) as exc:
        raise RunnerError(f"missing or malformed JUnit report: {exc}") from exc
    top = tree.getroot()
    if top.tag not in {"testsuites", "testsuite"}:
        raise RunnerError(f"unexpected JUnit root element <{top.tag}>")
    results: dict[Identity, str] = {}
    errors: list[str] = []
    counts = {"tests": 0, "failure": 0, "error": 0, "skipped": 0}

    def visit(element: ET.Element, ancestors: list[ET.Element]) -> None:
        for child in element:
            if child.tag == "testsuite":
                visit(child, ancestors + [child])
            elif child.tag == "testcase":
                record(child, ancestors)

    def record(case: ET.Element, ancestors: list[ET.Element]) -> None:
        name = case.get("name")
        if not name or not name.strip():
            raise RunnerError("testcase without a name")
        file = resolve_file(case, ancestors, root)
        if not ancestors:
            raise RunnerError(f"testcase '{name}' has no file wrapper suite")
        try:
            wrapper = normalise_file(ancestors[0].get("name") or "", root, allow_absolute=True)
        except RunnerError:
            wrapper = None
        if wrapper != file:
            raise RunnerError(
                f"testcase '{name}' in {file} has a missing or ambiguous file wrapper suite"
            )
        suite = tuple(s.get("name") or "" for s in ancestors[1:])
        if not all(part.strip() for part in suite):
            raise RunnerError(f"unnamed suite around '{name}' in {file}")
        tags = [child.tag for child in case]
        unsupported = [tag for tag in tags if tag not in STATES and tag not in IGNORED_CHILDREN]
        if unsupported:
            raise RunnerError(
                f"unsupported element(s) <{', '.join(sorted(set(unsupported)))}> under '{name}'"
            )
        states = [tag for tag in tags if tag in STATES]
        if len(states) > 1:
            raise RunnerError(f"'{name}' has more than one final state: {', '.join(states)}")
        identity = (file, suite, name)
        if identity in results:
            raise RunnerError(f"duplicate test identity: {describe(identity)}")
        counts["tests"] += 1
        state = "passed"
        if states:
            counts[states[0]] += 1
            state = "skipped" if states[0] == "skipped" else "failed"
        results[identity] = state
        failure = case.find("failure")
        if name in SYNTHETIC_NAMES:
            errors.append(f"synthetic runner test: {describe(identity)}")
        elif states == ["error"]:
            errors.append(f"<error> result: {describe(identity)}")
        elif failure is not None and (failure.get("uncaught") or "").lower() == "true":
            errors.append(f"uncaught failure: {describe(identity)}")

    visit(top, [top] if top.tag == "testsuite" else [])
    if counts["tests"] == 0:
        raise RunnerError("zero tests executed")
    declared = {
        "tests": top.get("tests"),
        "failure": top.get("failures"),
        "error": top.get("errors"),
        "skipped": top.get("skipped"),
    }
    for key, value in declared.items():
        if value is None:
            continue
        try:
            total = int(value)
        except ValueError as exc:
            raise RunnerError(f"non-numeric root total '{value}'") from exc
        if total != counts[key]:
            raise RunnerError(
                f"root {key} total {total} contradicts {counts[key]} observed testcase(s)"
            )
    return results, errors


def compare(
    results: dict[Identity, str], errors: list[str], allowed: set[Identity], exit_code: int
) -> tuple[int, list[str]]:
    failing = {identity for identity, state in results.items() if state == "failed"}
    problems = [f"RUNNER ERROR: {message}" for message in errors]
    if exit_code not in (0, 1):
        problems.append(
            f"RUNNER ERROR: runner exit status {exit_code} (signal, crash or unexpected status)"
        )
    elif exit_code == 0 and failing:
        problems.append("RUNNER ERROR: exit 0 contradicts failing testcases in the report")
    elif exit_code == 1 and not failing:
        problems.append(
            "RUNNER ERROR: exit 1 contradicts a report without ordinary failing testcases"
        )
    if problems:
        return 1, problems
    for identity in sorted(failing - allowed):
        problems.append(f"NEW FAILURE: {describe(identity)}")
    for identity in sorted(allowed):
        state = results.get(identity)
        if state == "passed":
            problems.append(
                f"FIXED BASELINE TEST — remove reviewed allowance: {describe(identity)}"
            )
        elif state in (None, "skipped"):
            reason = "absent" if state is None else "skipped"
            problems.append(f"BASELINE TEST NOT EXECUTED ({reason}): {describe(identity)}")
    if problems:
        return 1, problems
    if failing:
        return 0, [
            f"EXPECTED FAILURES ({len(failing)}): {describe(identity)}"
            for identity in sorted(failing)
        ]
    return 0, ["BASELINE OK: no failures and no allowances"]


ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
SUMMARY_RAN = re.compile(r"^\s*Ran (\d+) tests? across (\d+) files?\.", re.MULTILINE)
SUMMARY_ERRORS = re.compile(r"^\s*(\d+) errors?\s*$", re.MULTILINE)


def check_summary(console: str, observed: int) -> list[str]:
    """Cross-check Bun's console summary against the report (Bun omits files that fail to load)."""
    text = ANSI.sub("", console)
    ran = SUMMARY_RAN.findall(text)
    if not ran:
        return [
            "Bun console summary ('Ran N tests across M files.') not found; cannot confirm the report is complete"
        ]
    problems: list[str] = []
    errors = sum(int(count) for count in SUMMARY_ERRORS.findall(text))
    if errors:
        problems.append(
            f"Bun reported {errors} error(s) outside the report's testcases (a file failed to load or an error occurred between tests)"
        )
    total = int(ran[-1][0])
    if total != observed:
        problems.append(f"Bun ran {total} test(s) but the report contains {observed} testcase(s)")
    return problems


def run_bun(xml_path: Path, root: Path) -> tuple[int, str]:
    """Run the fixed full-suite command; stdout stays on the console and stderr is echoed as it is read."""
    argv = ["bun", "test", "--reporter=junit", "--reporter-outfile=" + str(xml_path)]
    captured: list[str] = []
    try:
        with subprocess.Popen(
            argv, cwd=root, shell=False, stderr=subprocess.PIPE, text=True, errors="replace"
        ) as process:
            assert process.stderr is not None
            for line in process.stderr:
                sys.stderr.write(line)
                captured.append(line)
            sys.stderr.flush()
            return process.wait(), "".join(captured)
    except OSError as exc:
        raise RunnerError(f"cannot run bun: {exc}") from exc


def run(root: Path, runner: Callable[[Path, Path], tuple[int, str]] = run_bun) -> int:
    root = root.resolve()
    try:
        allowed = load_baseline(root)
        with tempfile.TemporaryDirectory(prefix="bun-baseline-") as tmp:
            xml_path = Path(tmp).resolve() / "report.xml"
            exit_code, console = runner(xml_path, root)
            results, errors = parse_report(xml_path, root)
        errors += check_summary(console, len(results))
        code, lines = compare(results, errors, allowed, exit_code)
    except RunnerError as exc:
        print(f"RUNNER ERROR: {exc}", file=sys.stderr)
        return 1
    for line in lines:
        print(line, file=sys.stdout if code == 0 else sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        print(
            "Usage: check_baseline.py (takes no arguments; run from the repository root)",
            file=sys.stderr,
        )
        return 2
    return run(Path(os.getcwd()))


if __name__ == "__main__":
    sys.exit(main())
