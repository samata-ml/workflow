"""Read-only validation of opt-in script verification declarations."""

import json
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
TASK = re.compile(r"T[1-9][0-9]*\Z")


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def ids(value, label, *, allow_none=False):
    if allow_none and value.strip() == "None":
        return []
    result = [part.strip() for part in value.split(",")]
    if not result or any(not ID.fullmatch(item) for item in result):
        raise ValueError(f"{label}: invalid ID list")
    if len(result) != len(set(result)):
        raise ValueError(f"{label}: duplicate ID")
    return result


def manifest(root):
    path = root / "script-verification.json"

    data = json.loads(path.read_text(), object_pairs_hook=unique)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("manifest must declare version 1")
    checks, verify = data.get("checks"), data.get("verify")
    if not isinstance(checks, dict) or not isinstance(verify, list):
        raise ValueError("manifest requires checks object and verify array")
    for name, check in checks.items():
        if not ID.fullmatch(name) or not isinstance(check, dict):
            raise ValueError(f"invalid check: {name}")
        if check.get("runner") not in ("agent", "ci", "maintainer"):
            raise ValueError(f"{name}: invalid runner")
        if check.get("scope") not in ("full", "scoped") or not ID.fullmatch(
            str(check.get("mode", ""))
        ):
            raise ValueError(f"{name}: invalid scope or mode")
        argv, manual = check.get("argv"), check.get("manual")
        if (argv is None) == (manual is None):
            raise ValueError(f"{name}: declare argv or manual evidence")
        if argv is not None and (
            not isinstance(argv, list)
            or not argv
            or any(not isinstance(x, str) or not x for x in argv)
        ):
            raise ValueError(f"{name}: invalid argv")
        if manual is not None and (not isinstance(manual, str) or not manual.strip()):
            raise ValueError(f"{name}: invalid manual evidence")
        intro = check.get("introduced_by")
        if intro is not None and (not isinstance(intro, str) or not TASK.fullmatch(intro)):
            raise ValueError(f"{name}: invalid introducing task")
    if any(not isinstance(name, str) or name not in checks for name in verify) or len(
        verify
    ) != len(set(verify)):
        raise ValueError("verify contains unknown or duplicate IDs")
    for name in verify:
        if checks[name]["runner"] != "agent" or "argv" not in checks[name]:
            raise ValueError(f"{name}: root verify requires an agent argv check")
    return checks, verify


def preflight(root, text, tasks, blocks, *, target=None, execution=False):
    declarations = {}
    for tid, (start, end) in blocks.items():
        block = text[start:end]
        match = re.search(r"^- \*\*Verification:\*\*\s*checks:\s*(.+)$", block, re.M)
        if not match:
            continue
        selected = ids(match.group(1), f"{tid} checks")
        full = re.findall(r"^- \*\*Required full checks:\*\*\s*(.+)$", block, re.M)
        if len(full) != 1:
            raise ValueError(f"{tid}: exactly one Required full checks declaration is required")
        after = block[match.end() :].splitlines()[1:]
        if not after or not after[0].startswith("- **Required full checks:**"):
            raise ValueError(f"{tid}: Required full checks must immediately follow Verification")
        required = ids(full[0], f"{tid} required full checks", allow_none=True)
        if not set(required).issubset(selected):
            raise ValueError(f"{tid}: required full check absent from checks")
        declarations[tid] = (selected, required)
    if not declarations:
        return ["Legacy verification: no manifest checks declared"]
    checks, verify = manifest(root)
    rules = (root / "AGENTS.md").read_text()
    if not re.search(r"\]\((?:\./)?script-verification\.json\)", rules):
        raise ValueError("AGENTS.md must link the script-verification.json inventory")
    section = re.search(r"^## Verification Commands\s*\n(.*?)(?=^## |\Z)", rules, re.M | re.S)
    if not section:
        raise ValueError("AGENTS.md lacks Verification Commands")
    registered = re.findall(r"^\s*-\s*`([^`]+)`([^\n]*)", section.group(1), re.M)
    visiting, visited = set(), set()

    def ancestors(tid):
        if tid in visiting:
            raise ValueError(f"dependency cycle at {tid}")
        if tid in visited:
            return visited[tid]
        visiting.add(tid)
        result = set(tasks[tid].depends)
        for dep in tasks[tid].depends:
            if dep not in tasks:
                raise ValueError(f"{tid}: unknown dependency {dep}")
            result.update(ancestors(dep))
        visiting.remove(tid)
        visited[tid] = result
        return result

    visited = {}
    for tid in tasks:
        ancestors(tid)
    report = []
    for tid, (selected, required) in declarations.items():
        if target is not None and tid != target:
            continue
        for name in dict.fromkeys(selected + verify):
            if name not in checks:
                raise ValueError(f"{tid}: unknown check {name}")
            check = checks[name]
            if name in required and check["scope"] != "full":
                raise ValueError(f"{tid}: required full check {name} is scoped")
            intro = check.get("introduced_by")
            if intro and intro not in tasks:
                raise ValueError(f"{tid}: unknown introducing task {intro}")
            if intro and intro not in visited[tid] | {tid}:
                raise ValueError(f"{tid}: {name} introduced outside dependency chain")
            argv = check.get("argv")
            if check["runner"] == "agent" and argv:
                command = shlex.join(argv)
                for rule, note in registered:
                    restricted = re.search(r"maintainer|CI only", note, re.I)
                    if restricted and (command == rule or command.startswith(rule + " ")):
                        raise ValueError(f"{tid}: {name} requests a restricted command: {command}")
            if argv and check["runner"] == "agent":
                executable = argv[0]
                present = (
                    (root / executable).is_file()
                    if "/" in executable
                    else shutil.which(executable) is not None
                )
                if executable == "bun" and len(argv) >= 3 and argv[1] == "run":
                    package = root / "package.json"
                    scripts = (
                        json.loads(package.read_text()).get("scripts", {})
                        if package.is_file()
                        else {}
                    )
                    present = present and argv[2] in scripts
                elif (
                    len(argv) > 1
                    and executable in ("python", "python3", "bash", "sh", "bun")
                    and not argv[1].startswith("-")
                ):
                    present = present and (root / argv[1]).is_file()
                if not present and not intro:
                    raise ValueError(f"{tid}: {name} missing command {executable}")
                if not present and execution:
                    raise ValueError(f"{tid}: {name} missing required entry point")
                if not present and intro and intro != tid and tasks[intro].done:
                    raise ValueError(f"{tid}: {name} missing command after {intro} completed")
            detail = "root" if name in verify else "manual evidence required"
            report.append(
                f"{tid}: {name}: {detail}; owner={check['runner']}; scope={check['scope']}; mode={check['mode']}; {check.get('argv', check.get('manual'))}"
            )
    return report


def run(root):
    """Execute the registered root steps once and emit run-local observations."""
    checks, verify = manifest(root)
    directory = os.environ.get("AGENT_WORKFLOW_VERIFY_DIR")
    run_id = os.environ.get("AGENT_WORKFLOW_VERIFY_RUN")
    if not directory and not run_id:
        with tempfile.TemporaryDirectory(prefix="script-verification-") as directory:
            return run_steps(root, checks, verify, Path(directory), uuid.uuid4().hex)
    if not directory or not run_id:
        raise ValueError("runner requires both run directory and identity")
    return run_steps(root, checks, verify, Path(directory), run_id)


def run_steps(root, checks, verify, dest, run_id):
    dest.mkdir(parents=True, exist_ok=True)
    outcomes = []
    for name in verify:
        check = checks[name]
        argv = check["argv"]
        print(f"STEP {name}: mode={check['mode']} argv={shlex.join(argv)}", flush=True)
        try:
            result = subprocess.run(
                argv,
                cwd=root,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=1800,
            )
            output, code = result.stdout or "", result.returncode
        except subprocess.TimeoutExpired as exc:
            output, code = str(exc), 124
        except OSError as exc:
            output, code = str(exc), 127
        print(output, end="" if output.endswith("\n") else "\n", flush=True)
        print(f"STEP {name}: exit={code}", flush=True)
        outcome = {"id": name, "argv": argv, "mode": check["mode"], "exit": code}
        try:
            structured = json.loads(output)
        except ValueError:
            structured = None
        counts = structured.get("counts") if isinstance(structured, dict) else None
        if valid_counts(counts):
            outcome["counts"] = counts
        outcomes.append(outcome)
        if code:
            break
    payload = {
        "version": 1,
        "run": run_id,
        "manifest": hashlib.sha256((root / "script-verification.json").read_bytes()).hexdigest(),
        "steps": outcomes,
    }
    tmp = dest / "steps.tmp"
    tmp.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    os.replace(tmp, dest / "steps.json")
    return 0 if len(outcomes) == len(verify) and all(item["exit"] == 0 for item in outcomes) else 1


def valid_counts(counts):
    return (
        isinstance(counts, dict)
        and set(counts) == {"passed", "failed"}
        and all(type(value) is int and value >= 0 for value in counts.values())
    )


def validate_results(root, directory, run_id):
    """Validate exactly the root manifest's observed results and run identity."""
    checks, verify = manifest(root)
    try:
        payload = json.loads(
            (directory / "steps.json").read_text(encoding="utf-8"), object_pairs_hook=unique
        )
    except (OSError, ValueError) as exc:
        raise ValueError(f"missing or malformed root step evidence: {exc}") from exc
    digest = hashlib.sha256((root / "script-verification.json").read_bytes()).hexdigest()
    if (
        not isinstance(payload, dict)
        or payload.get("version") != 1
        or payload.get("run") != run_id
        or payload.get("manifest") != digest
    ):
        raise ValueError("stale or malformed root step evidence")
    steps = payload.get("steps")
    if not isinstance(steps, list) or len(steps) != len(verify):
        raise ValueError("missing or unexpected root step evidence")
    for name, step in zip(verify, steps):
        if (
            not isinstance(step, dict)
            or set(step)
            not in ({"id", "argv", "mode", "exit"}, {"id", "argv", "mode", "exit", "counts"})
            or (
                "counts" in step
                and (not valid_counts(step["counts"]) or step["counts"]["failed"] != 0)
            )
            or step["id"] != name
            or step["argv"] != checks[name]["argv"]
            or step["mode"] != checks[name]["mode"]
            or type(step["exit"]) is not int
            or step["exit"] != 0
        ):
            raise ValueError(f"invalid, failing or wrong-mode root step evidence for {name}")
    return steps


if __name__ == "__main__":
    if sys.argv[1:] != ["--run"]:
        print("usage: script_verification.py --run", file=sys.stderr)
        sys.exit(2)
    try:
        sys.exit(run(Path.cwd()))
    except (ValueError, OSError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        sys.exit(1)
