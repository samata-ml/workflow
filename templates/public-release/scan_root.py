#!/usr/bin/env python3
"""Scan an exported release root for secrets, private paths, citations and bad links.

At the top level of a Git work tree only the files Git would publish are read:
tracked files and untracked files that are not ignored. Any other root is walked whole.
"""

import argparse
import json
import os
import pwd
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

ALLOWLIST = "templates/public-release/scan-allowlist.json"
ALLOWLISTABLE = {"citation", "archive-link"}
# Plan and request closure moves finished documents into these lifecycle archives
# and repoints links at them, so links into them are expected, not stale.
LIFECYCLE_ARCHIVES = ("specification/plans/archive/", "specification/requests/archive/")
# Inherited variables that would point git at another repository than the scanned root.
GIT_LOCATION = frozenset(
    (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE",
        "GIT_PREFIX",
    )
)

SECRETS = (
    ("GitHub or npm token", re.compile(r"(?:ghp_|gho_|ghu_|ghs_|ghr_|github_pat_|npm_)\w{20,}")),
    ("AWS access key ID", re.compile(r"AKIA[A-Z0-9]{16}")),
    ("PEM private key header", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")),
)
CITATION = re.compile(
    r"(?<![\w./-])(?:[A-Za-z0-9][\w.-]*/)?[A-Za-z0-9][\w.-]*@[0-9a-fA-F]{7,40}(?![0-9a-fA-F])"
)
PINNED_USES = re.compile(
    r"^(\s*(?:-\s+)?uses:\s*)([\"']?)"
    r"[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}"
    r"\2(?=\s+#|\s*$)"
)
INLINE_LINK = re.compile(r"\]\(\s*(<[^>\n]*>|[^\s)]+)")
REFERENCE_LINK = re.compile(r"^ {0,3}\[[^\]\n]+\]:\s*(<[^>\n]*>|\S+)")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
CODE_SPAN = re.compile(r"(`+).+?\1")
PLACEHOLDER = re.compile(r"<[A-Za-z][\w-]*>")
SCHEME = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//)")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    scan: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: [{self.scan}] {self.message}"


def home_directories() -> set[str]:
    homes = {os.path.expanduser("~")}
    try:
        homes.add(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        pass
    homes |= {os.path.realpath(home) for home in homes}
    return {home.rstrip("/") for home in homes if home.rstrip("/")}


def private_pattern(prefix: str) -> re.Pattern[str]:
    return re.compile(re.escape(prefix) + ("" if prefix.endswith("/") else r"(?![\w.-])"))


def link_targets(line: str, in_code_span_free: bool) -> list[str]:
    text = CODE_SPAN.sub("", line) if in_code_span_free else line
    targets = [match.group(1) for match in INLINE_LINK.finditer(text)]
    reference = REFERENCE_LINK.match(text)
    if reference:
        targets.append(reference.group(1))
    return [
        target[1:-1].strip() if target.startswith("<") else target for target in targets if target
    ]


def target_path(target: str) -> str:
    return unquote(re.split(r"[#?]", target, maxsplit=1)[0])


def in_lifecycle_archive(root: Path, directory: Path, link: str) -> bool:
    base = root if link.startswith("/") else directory
    resolved = Path(os.path.normpath(base / link.lstrip("/")))
    if not resolved.is_relative_to(root):
        return False
    return resolved.relative_to(root).as_posix().startswith(LIFECYCLE_ARCHIVES)


def load_allowlist(root: Path) -> tuple[set[tuple[str, int, str]], list[Finding]]:
    path = root / ALLOWLIST
    if not path.is_file():
        return set(), []
    problems = []
    exempt = set()
    try:
        entries = json.loads(path.read_text(encoding="utf-8")).get("entries", [])
        if not isinstance(entries, list):
            raise ValueError("entries must be a list")
    except (OSError, ValueError, AttributeError) as error:
        return set(), [Finding(ALLOWLIST, 1, "allowlist", f"unreadable allowlist: {error}")]
    for index, entry in enumerate(entries, 1):
        valid = (
            isinstance(entry, dict)
            and entry.keys() == {"file", "line", "scan", "reason"}
            and isinstance(entry["file"], str)
            and isinstance(entry["line"], int)
            and not isinstance(entry["line"], bool)
            and isinstance(entry["reason"], str)
            and entry["reason"].strip()
            and entry["scan"] in ALLOWLISTABLE
        )
        if valid:
            exempt.add((entry["file"], entry["line"], entry["scan"]))
        else:
            problems.append(
                Finding(
                    ALLOWLIST,
                    1,
                    "allowlist",
                    f"entry {index} is not applied: it needs file, line, a reason and a scan "
                    f"of {sorted(ALLOWLISTABLE)}; no entry exempts a secret, private path "
                    "or broken link",
                )
            )
    return exempt, problems


def walked_files(root: Path) -> list[Path]:
    """Every file under root in os.walk order, skipping only .git at the root."""
    paths = []
    for directory, names, files in os.walk(root):
        directory = Path(directory)
        if directory == root:
            names[:] = sorted(name for name in names if name != ".git")
            files = [name for name in files if name != ".git"]
        else:
            names.sort()
        paths += [directory / name for name in sorted(files)]
    return paths


def git_output(root: Path, *args: str) -> bytes | None:
    environment = {key: value for key, value in os.environ.items() if key not in GIT_LOCATION}
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def published_files(root: Path) -> list[Path] | None:
    """Tracked and unignored untracked files when root is the top of a Git work tree.

    None means root is not a work tree's top level, so the caller walks it instead.
    Paths come in os.walk order: in each directory, its files by name, then its
    subdirectories by name.
    """
    top = git_output(root, "rev-parse", "--show-toplevel")
    if not top or Path(os.fsdecode(top.rstrip(b"\n"))).resolve() != root.resolve():
        return None
    listed = git_output(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if listed is None:
        return None
    names = {os.fsdecode(name) for name in listed.split(b"\0") if name}

    def walk_order(name: str) -> list[tuple[int, str]]:
        parts = name.split("/")
        return [(1, part) for part in parts[:-1]] + [(0, parts[-1])]

    return [root / name for name in sorted(names, key=walk_order)]


def scan_root(root: Path, private_paths: list[str] | None = None) -> list[Finding]:
    root = Path(root)
    patterns = [private_pattern(prefix) for prefix in private_paths or [] if prefix]
    patterns += [private_pattern(home) for home in sorted(home_directories())]
    exempt, findings = load_allowlist(root)

    paths = published_files(root)
    for path in walked_files(root) if paths is None else paths:
        directory, name = path.parent, path.name
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        relative = path.relative_to(root).as_posix()
        markdown = name.endswith(".md")
        yaml = name.endswith((".yml", ".yaml"))
        fence = ""
        for number, line in enumerate(text.splitlines(), 1):

            def report(scan: str, message: str) -> None:
                if (relative, number, scan) not in exempt:
                    findings.append(Finding(relative, number, scan, message))

            for label, pattern in SECRETS:
                if pattern.search(line):
                    report("secret", f"{label} (value withheld)")
            if any(pattern.search(line) for pattern in patterns):
                report("private-path", "private path or home directory")
            cited = PINNED_USES.sub(r"\1", line, count=1) if yaml else line
            if CITATION.search(cited):
                report("citation", "repository citation by commit")
            if not markdown:
                continue

            marker = FENCE.match(line)
            if marker:
                if not fence:
                    fence = marker.group(1)[0] * len(marker.group(1))
                elif marker.group(1).startswith(fence):
                    fence = ""
            for target in link_targets(line, False):
                link = target_path(target)
                if "archive" in link.split("/")[:-1] and not in_lifecycle_archive(
                    root, directory, link
                ):
                    report("archive-link", f"link into an archive: {target}")
            if fence or marker:
                continue
            for target in link_targets(line, True):
                if SCHEME.match(target) or target.startswith("#") or PLACEHOLDER.search(target):
                    continue
                link = target_path(target)
                if not link:
                    continue
                base = root if link.startswith("/") else directory
                resolved = Path(os.path.normpath(base / link.lstrip("/")))
                if not resolved.is_relative_to(root) or not os.path.lexists(resolved):
                    report("broken-link", f"relative link does not resolve in the root: {target}")
    return sorted(findings, key=lambda found: (found.path, found.line, found.scan))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory to scan")
    parser.add_argument(
        "--private-path",
        action="append",
        default=[],
        help="additional private path prefix (repeatable)",
    )
    args = parser.parse_args()
    if args.root.is_symlink() or not args.root.is_dir():
        print("scan refused: root must be an existing, non-symlink directory", file=sys.stderr)
        return 2
    findings = scan_root(args.root, args.private_path)
    for finding in findings:
        print(finding, file=sys.stderr)
    if findings:
        print(f"scan failed: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print(f"scan passed: {args.root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
