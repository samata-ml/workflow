"""Temporary Git repositories for the GitHub tooling tests (standard library only)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV_BASE = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


class Repo:
    """A throwaway repository; commits are made with explicit author and committer identities."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="gh-fixture-")
        self.path = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.com")

    def cleanup(self) -> None:
        self._tmp.cleanup()

    def env(
        self, author: tuple[str, str], committer: tuple[str, str] | None = None
    ) -> dict[str, str]:
        committer = committer or author
        env = {**os.environ, **ENV_BASE}
        env.update(
            GIT_AUTHOR_NAME=author[0],
            GIT_AUTHOR_EMAIL=author[1],
            GIT_COMMITTER_NAME=committer[0],
            GIT_COMMITTER_EMAIL=committer[1],
        )
        return env

    def git(self, *args: str, env: dict[str, str] | None = None, check: bool = True) -> str:
        result = subprocess.run(
            ["git", *args],
            cwd=self.path,
            capture_output=True,
            text=True,
            env=env or {**os.environ, **ENV_BASE},
            check=False,
        )
        if check and result.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr}")
        return result.stdout.strip()

    def write(self, name: str, content: bytes | str | None) -> None:
        target = self.path / name
        if content is None:
            target.unlink()
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)

    def commit(
        self,
        files: dict[str, bytes | str | None],
        message: str = "change",
        author: tuple[str, str] = ("Fixture", "fixture@example.com"),
        committer: tuple[str, str] | None = None,
    ) -> str:
        for name, content in files.items():
            self.write(name, content)
        self.git("add", "-A")
        self.git(
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            message,
            env=self.env(author, committer),
        )
        return self.sha()

    def sha(self, ref: str = "HEAD") -> str:
        return self.git("rev-parse", ref)

    def branch(self, name: str, start: str = "HEAD") -> None:
        self.git("checkout", "-q", "-b", name, start)

    def checkout(self, name: str) -> None:
        self.git("checkout", "-q", name)

    def merge(
        self,
        other: str,
        message: str,
        author: tuple[str, str],
        committer: tuple[str, str] | None = None,
    ) -> str:
        self.git("merge", "-q", "--no-ff", "-m", message, other, env=self.env(author, committer))
        return self.sha()

    def bulk_commits(
        self, count: int, message: str = "bulk\n\nSigned-off-by: Fixture <fixture@example.com>"
    ) -> None:
        """Add `count` empty commits quickly through fast-import."""
        parent = self.sha()
        stream = []
        for i in range(count):
            body = message.encode()
            stream.append(
                b"commit refs/heads/bulk\n"
                b"author Fixture <fixture@example.com> %d +0000\n"
                b"committer Fixture <fixture@example.com> %d +0000\n"
                b"data %d\n%s\n"
                % (1_700_000_000 + i, 1_700_000_000 + i, len(body), body)
                + (b"from %s\n" % parent.encode() if i == 0 else b"")
                + b"\n"
            )
        subprocess.run(
            ["git", "fast-import", "--quiet"],
            cwd=self.path,
            input=b"".join(stream),
            check=True,
            env={**os.environ, **ENV_BASE},
        )
        self.git("reset", "-q", "--hard", "bulk")


def run_script(
    name: str, repo: Repo, *args: str, timeout: int = 60
) -> subprocess.CompletedProcess[str]:
    """Run a hub script as a CLI inside `repo`."""
    return subprocess.run(
        [sys.executable, str(HERE / name), *args],
        cwd=getattr(repo, "path", repo),
        capture_output=True,
        text=True,
        env={**os.environ, **ENV_BASE},
        timeout=timeout,
        check=False,
    )
