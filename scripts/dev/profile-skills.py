#!/usr/bin/env python3
"""Link this clone's lifecycle skills into an isolated, empty-home session profile.

Run with HOME set to an empty profile directory. Nothing is written outside it.
"""

import argparse
import os
import pwd
import sys
from pathlib import Path


def clone_root(start: Path) -> Path:
    for parent in start.parents:
        if (parent / "global-skills").is_dir() and (parent / "subagents").is_dir():
            return parent
    raise ValueError("no clone with global-skills and subagents above this script")


def profile_home() -> Path:
    value = os.environ.get("HOME", "")
    if not value or not os.path.isabs(value):
        raise ValueError("HOME must be an absolute path to the profile directory")
    profile = Path(value)
    account = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if profile.resolve() == account.resolve() or profile.resolve() == Path("/"):
        raise ValueError(
            "HOME is the account's real home directory; set it to an empty profile directory"
        )
    return profile


def link(target: Path, name: Path, made: list[str]) -> None:
    if name.is_symlink():
        if name.readlink() == target:
            return
        name.unlink()
    elif name.exists():
        raise ValueError(f"profile path exists and is not a link: {name}")
    name.parent.mkdir(parents=True, exist_ok=True)
    name.symlink_to(target)
    made.append(f"{name} -> {target}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        profile = profile_home().absolute()
        clone = clone_root(Path(__file__).resolve())
        skills = sorted(
            path for path in (clone / "global-skills").iterdir() if (path / "SKILL.md").is_file()
        )
        scout = clone / "subagents" / "codebase-scout.md"
        if not skills or not scout.is_file():
            raise ValueError("the clone has no lifecycle skills or codebase-scout subagent")
        shared = profile / ".agents" / "skills"
        made: list[str] = []
        for skill in skills:
            link(skill, shared / skill.name, made)
        link(shared, profile / ".claude" / "skills", made)
        link(shared, profile / ".gemini" / "config" / "skills", made)
        link(scout, profile / ".claude" / "agents" / "codebase-scout.md", made)
    except (OSError, ValueError) as error:
        print(f"profile refused: {error}", file=sys.stderr)
        return 1
    print(f"profile ready: {profile} ({len(made)} link(s) changed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
