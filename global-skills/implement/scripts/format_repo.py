"""Format tracked regular files with the configured language-specific tools."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Sequence


PRETTIER_EXTENSIONS = {
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".json",
    ".jsonc",
    ".css",
    ".html",
}


def valid_paths(root: Path, paths: Sequence[str], reject_leading_dash: bool = False) -> list[str]:
    root = root.resolve()
    result = []
    for raw in paths:
        path = Path(raw)
        if (
            not raw
            or path.is_absolute()
            or ".." in path.parts
            or (reject_leading_dash and (raw.startswith("-") or any(c in raw for c in "*?[]{}!\\")))
        ):
            raise ValueError(f"Expected a literal repository-relative file: {raw}")
        candidate = root / path
        if candidate.is_symlink():
            continue
        if not candidate.resolve().is_relative_to(root):
            raise ValueError(f"Path escapes repository: {raw}")
        if not candidate.is_file():
            continue
        result.append(raw)
    return result


def tracked_paths(root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "--stage", "-z"], cwd=root, capture_output=True, check=True
    )
    paths = []
    for record in result.stdout.split(b"\0"):
        if not record:
            continue
        metadata, name = record.split(b"\t", 1)
        mode, _, stage = metadata.split()
        if mode in (b"100644", b"100755") and stage == b"0":
            paths.append(name.decode(sys.getfilesystemencoding(), "surrogateescape"))
    return paths


def prettier_config(root: Path) -> bool:
    if any(
        (root / name).is_file()
        for name in (
            ".prettierrc",
            ".prettierrc.json",
            ".prettierrc.js",
            ".prettierrc.cjs",
            ".prettierrc.mjs",
        )
    ):
        return True
    package = root / "package.json"
    if package.is_file():
        return "prettier" in json.loads(package.read_text())
    return False


def ruff_config(root: Path) -> bool:
    if any((root / name).is_file() for name in ("ruff.toml", ".ruff.toml")):
        return True
    project = root / "pyproject.toml"
    return project.is_file() and bool(
        re.search(r"^\s*\[tool\.ruff\]", project.read_text(), re.MULTILINE)
    )


def prettier_binary(root: Path) -> str | None:
    result = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        candidate = Path(result.stdout.strip()).parent / "node_modules/.bin/prettier"
        if candidate.is_file():
            return str(candidate)
    return shutil.which("prettier")


def run_paths(
    root: Path, paths: Sequence[str], check: bool, reject_leading_dash: bool = False
) -> tuple[bool, str]:
    try:
        paths = valid_paths(root, paths, reject_leading_dash)
        if paths:
            ignored = subprocess.run(
                ["git", "check-ignore", "-z", "--stdin"],
                cwd=root,
                input="\0".join(f"./{path}" for path in paths) + "\0",
                capture_output=True,
                text=True,
            )
            if ignored.returncode not in (0, 1):
                return False, f"git check-ignore failed: {ignored.stderr}"
            ignored_paths = set(ignored.stdout.split("\0"))
            paths = [path for path in paths if f"./{path}" not in ignored_paths]
        dprint_config = next(
            (name for name in ("dprint.json", ".dprint.json") if (root / name).is_file()), None
        )
        groups = {
            "prettier": [p for p in paths if Path(p).suffix in PRETTIER_EXTENSIONS]
            if prettier_config(root)
            else [],
            "dprint": [p for p in paths if Path(p).suffix == ".md"] if dprint_config else [],
            "ruff": [p for p in paths if Path(p).suffix == ".py"] if ruff_config(root) else [],
            "zig": [p for p in paths if Path(p).suffix == ".zig"],
        }
        for tool, selected in groups.items():
            if not selected:
                continue
            binary = prettier_binary(root) if tool == "prettier" else shutil.which(tool)
            if not binary:
                return False, f"{tool} not found for: {', '.join(selected)}"
            if tool == "prettier":
                args = [binary, "--check" if check else "--write", "--", *selected]
            elif tool == "dprint":
                args = [
                    binary,
                    "check" if check else "fmt",
                    "--config",
                    dprint_config,
                    "--incremental=false",
                    "--allow-no-files",
                    "--",
                    *selected,
                ]
            elif tool == "ruff":
                args = [
                    binary,
                    "format",
                    "--force-exclude",
                    *(["--check"] if check else []),
                    "--",
                    *selected,
                ]
            else:
                args = [
                    binary,
                    "fmt",
                    *(["--check"] if check else []),
                    *[f"./{p}" if p.startswith("-") else p for p in selected],
                ]
            result = subprocess.run(args, cwd=root, capture_output=True, text=True)
            if result.returncode:
                return (
                    False,
                    f"{tool} failed for {', '.join(selected)}: {result.stderr or result.stdout}",
                )
        return True, ""
    except (OSError, ValueError, json.JSONDecodeError, subprocess.CalledProcessError) as error:
        return False, str(error)


def check_paths(root: Path, rel_paths: Sequence[str]) -> tuple[bool, str]:
    return run_paths(root, rel_paths, True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--paths", nargs="+")
    args = parser.parse_args()
    root = Path.cwd().resolve()
    try:
        paths = args.paths if args.paths is not None else tracked_paths(root)
        ok, detail = run_paths(root, paths, args.check, args.paths is not None)
    except (OSError, subprocess.CalledProcessError) as error:
        ok, detail = False, str(error)
    if not ok:
        print(f"Format failed: {detail}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
