"""Recoverable worktree-local plan record transactions."""

from __future__ import annotations

import base64
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import stat
import tempfile


@dataclass(frozen=True)
class Change:
    path: Path
    before: bytes | None
    after: bytes | None


def is_history_path(plan: Path) -> bool:
    """True for a plan history sidecar: plans/history/<slug>.md or plans/archive/history/<slug>.md."""
    parents = plan.absolute().parents
    return (
        len(parents) > 3
        and parents[0].name == "history"
        and (
            (parents[1].name == "plans" and parents[2].name == "specification")
            or (
                parents[1].name == "archive"
                and parents[2].name == "plans"
                and parents[3].name == "specification"
            )
        )
    )


def plan_root(plan: Path) -> Path:
    if is_history_path(plan):
        raise ValueError(f"{plan} is a plan history file; pass the plan")
    plan = plan.absolute()
    parents = plan.parents
    if (
        parents[0].name == "archive"
        and parents[1].name == "plans"
        and parents[2].name == "specification"
    ):
        return parents[3]
    if parents[0].name == "plans" and parents[1].name == "specification":
        return parents[2]
    return parents[0]


def operations_dir(root: Path) -> Path:
    return checked_path(root, root / ".agent-workflow" / "operations")


def checked_path(root: Path, path: Path) -> Path:
    path = path.absolute()
    if not path.is_relative_to(root) or path.resolve() != root.resolve() / path.relative_to(root):
        raise ValueError(f"Operation path escapes the worktree or follows a symlink: {path}")
    return path


def read_bytes(path: Path) -> bytes | None:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise ValueError(f"Expected a regular file: {path}")
    return path.read_bytes()


def replace(path: Path, expected: bytes | None, contents: bytes | None) -> None:
    if read_bytes(path) != expected:
        raise ValueError(f"File changed during operation: {path}")
    if contents is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if expected is not None else 0o644
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(contents)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(mode)
        if read_bytes(path) != expected:
            raise ValueError(f"File changed during operation: {path}")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def encode(data: bytes | None) -> str | None:
    return base64.b64encode(data).decode("ascii") if data is not None else None


def decode(data: str | None) -> bytes | None:
    return base64.b64decode(data, validate=True) if data is not None else None


def unfinished(root: Path) -> str | None:
    journal = operations_dir(root) / "pending.json"
    data = read_bytes(journal)
    if data is None:
        return None
    return json.loads(data)["command"]


def assert_readable(root: Path) -> None:
    command = unfinished(root)
    if command:
        raise ValueError(f"Unfinished operation in {root}; retry: {command}")


@dataclass(frozen=True)
class Operation:
    root: Path
    journal: Path
    command: str
    recovered: bool = False

    def commit(self, changes: list[Change]) -> None:
        pending: list[Change] = []
        seen: set[Path] = set()
        for change in changes:
            path = checked_path(self.root, change.path)
            if path in seen or read_bytes(path) != change.before:
                raise ValueError(f"Duplicate or changed operation path: {path}")
            seen.add(path)
            if change.before != change.after:
                pending.append(Change(path, change.before, change.after))
        if not pending:
            return
        if len(pending) == 1:
            change = pending[0]
            replace(change.path, change.before, change.after)
            return
        journal_data = {
            "command": self.command,
            "changes": [
                [str(item.path.relative_to(self.root)), encode(item.before), encode(item.after)]
                for item in pending
            ],
        }
        replace(self.journal, None, json.dumps(journal_data).encode("utf-8"))
        try:
            for change in pending:
                replace(change.path, change.before, change.after)
        except (OSError, ValueError) as error:
            try:
                self.recover()
            except (OSError, ValueError) as recovery:
                raise ValueError(f"{error}; {recovery}") from error
            raise
        self.journal.unlink()

    def recover(self) -> bool:
        data = json.loads(self.journal.read_bytes())
        changes = [
            Change(checked_path(self.root, self.root / path), decode(before), decode(after))
            for path, before, after in data["changes"]
        ]
        current = [read_bytes(change.path) for change in changes]
        completed = all(value == change.after for change, value in zip(changes, current))
        conflicts = [
            str(change.path)
            for change, value in zip(changes, current)
            if value not in (change.before, change.after)
        ]
        if not completed:
            for change, value in reversed(list(zip(changes, current))):
                if value == change.after:
                    replace(change.path, change.after, change.before)
        if conflicts:
            raise ValueError(
                "Operation recovery found external edits at "
                + ", ".join(conflicts)
                + f"; resolve them and retry: {self.command}"
            )
        self.journal.unlink()
        return completed


@contextmanager
def operation(root: Path, command: str):
    root = root.absolute()
    directory = operations_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / "lock"
    journal = directory / "pending.json"
    descriptor = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        current = Operation(root, journal, command)
        interrupted = unfinished(root)
        if interrupted is not None:
            if interrupted != command:
                raise ValueError(f"Unfinished operation in {root}; retry: {interrupted}")
            recovered = current.recover()
            current = Operation(root, journal, command, recovered)
        yield current
