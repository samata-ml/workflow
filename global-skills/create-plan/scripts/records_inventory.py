"""Read tracked limitation candidates at the pinned repository revision."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile


SKIP = frozenset(
    {
        ".agent-workflow",
        ".agents",
        ".claude",
        ".codex",
        ".git",
        ".pending",
        ".worktrees",
        "__pycache__",
        "coverage",
        "dist",
        "node_modules",
        "vendor",
        "target",
    }
)
CANDIDATE = re.compile(
    r"\b(?:TODO|FIXME)\b|\b(?:known (?:limitations?|gaps?|issues?)|outstanding (?:work|issues?|items?|limitations?)"
    r"|deferred|follow[- ]up|still (?:missing|pending|unsupported)|not (?:yet implemented|currently supported))\b",
    re.IGNORECASE,
)
ACTIONS = re.compile(r"^\s*(?:- |\* |\d+\. |\| )")
TITLE = re.compile(r"^#{1,6}\s+(.+)$")
LIMITATIONS = re.compile(
    r"^(?:Known limitations?|Known gaps?|Deferred(?: work)?|Outstanding(?: work)?|Follow[- ]ups?)\b",
    re.I,
)


def git(root: Path, *argv: str) -> bytes:
    result = subprocess.run(["git", "--no-optional-locks", *argv], cwd=root, capture_output=True)
    if result.returncode:
        raise ValueError(f"git {argv[0]}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def inventory(root: Path):
    revision = git(root, "rev-parse", "HEAD").decode().strip()
    entries = git(root, "ls-tree", "-rz", "--full-tree", revision).split(b"\0")
    names: list[tuple[str, str]] = []
    for entry in entries:
        if not entry:
            continue
        head, name = entry.split(b"\t", 1)
        mode, kind, oid = head.decode().split()
        file = Path(name.decode("utf-8"))
        if (
            kind != "blob"
            or mode not in {"100644", "100755"}
            or SKIP.intersection(file.parts)
            or file.as_posix() == "specification/plans/BACKLOG.md"
        ):
            continue
        names.append((str(file), oid))
    if not names:
        return
    # Send one object at a time so Git cannot buffer the entire selected tree.
    with tempfile.TemporaryFile() as errors:
        child = subprocess.Popen(
            ["git", "--no-optional-locks", "cat-file", "--batch"],
            cwd=root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
        )
        try:
            for file, oid in names:
                child.stdin.write((oid + "\n").encode())
                child.stdin.flush()
                header = child.stdout.readline()
                parts = header.rstrip(b"\n").split()
                if (
                    not header.endswith(b"\n")
                    or len(parts) != 3
                    or parts[0] != oid.encode()
                    or parts[1] != b"blob"
                    or not parts[2].isdigit()
                ):
                    raise ValueError(f"git cat-file: invalid blob header for {file}")
                size = int(parts[2])
                data = child.stdout.read(size)
                if len(data) != size or child.stdout.read(1) != b"\n":
                    raise ValueError(f"git cat-file: truncated blob for {file}")
                if b"\0" in data:
                    del data
                    continue
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    del data
                    continue
                section = ""
                for number, line in enumerate(text.splitlines(), 1):
                    heading = TITLE.match(line)
                    if heading:
                        section = heading[1].strip()
                    candidate = CANDIDATE.search(line)
                    in_queue = Path(file).name == "HUMAN.md" and ACTIONS.match(line)
                    in_limitations = LIMITATIONS.match(section) and ACTIONS.match(line)
                    if candidate or in_queue or in_limitations:
                        yield {
                            "revision": revision,
                            "path": file,
                            "line": number,
                            "section": section,
                            "text": line.strip(),
                        }
                del text, data
            child.stdin.close()
            if child.stdout.read(1) or child.wait():
                errors.seek(0)
                raise ValueError(
                    f"git cat-file: read error {errors.read().decode('utf-8', 'replace').strip()}"
                )
        except (OSError, ValueError) as exc:
            child.kill()
            child.wait()
            raise ValueError(f"git cat-file: {exc}") from exc
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            child.stdout.close()
            if not child.stdin.closed:
                child.stdin.close()


def run_inventory(root: Path) -> None:
    for candidate in inventory(root):
        print(json.dumps(candidate, ensure_ascii=False))
