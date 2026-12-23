#!/usr/bin/env python3
"""Check the shared community files, as templates or as adopted in a repository.

Usage: check_community.py <root> [--adopted]

Without --adopted, <root> is a template tree laid out like templates/community/.
With --adopted, <root> is a repository root and only the community files present
are checked. Prints one PASS|FAIL line per check, then RESULT: PASS|FAIL.
Exit 0 on pass, 1 on any failure, 2 when <root> is missing or the usage is wrong.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCANNER = HERE.parent / "public-release" / "scan_root.py"
sys.path.insert(0, str(SCANNER.parent))

import scan_root  # noqa: E402  (link parsing shared with the scanner)

SCAN_TIMEOUT = 60
INTAKE_LABELS = frozenset(
    {
        "deferred",
        "maintainer-action",
        "request",
        "plan",
        "accepted",
        "needs-triage",
        "plan:draft",
        "plan:ready-for-review",
        "plan:ready",
        "plan:implemented",
    }
)
TOP_DOCS = ("CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md", "FORKS.md")
PR_TEMPLATE = ".github/PULL_REQUEST_TEMPLATE.md"
ISSUE_DIR = ".github/ISSUE_TEMPLATE"
ORG_DOCS = ("org-defaults/SECURITY.md", "org-defaults/CODE_OF_CONDUCT.md")
ORG_PROFILE = "org-defaults/profile/README.md"
EVIDENCE_KEYS = ("Base:", "Head:", "Governance-Pin:", "Review:", "Code-Owner-Review:", "Check:")
CONDUCT_CONTACT = "bets_article.5p@icloud.com"
BRACES = re.compile(r"\{\{(.*?)\}\}")
UPPER_SNAKE = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*")
TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


class Report:
    def __init__(self) -> None:
        self.failed = False

    def check(self, ok: bool, name: str, rule: str) -> None:
        self.failed = self.failed or not ok
        print(f"{'PASS' if ok else 'FAIL'} {name}: {rule}")


def community_files(root: Path, adopted: bool) -> list[str]:
    """Relative paths of the community files present under root."""
    names = list(TOP_DOCS) + [PR_TEMPLATE]
    issue_dir = root / ISSUE_DIR
    if issue_dir.is_dir():
        names += sorted(
            f"{ISSUE_DIR}/{path.name}" for path in issue_dir.iterdir() if path.suffix == ".yml"
        )
    if not adopted:
        names += list(ORG_DOCS) + [ORG_PROFILE]
    return [name for name in names if (root / name).is_file()]


def read(root: Path, name: str) -> str:
    return (root / name).read_text(encoding="utf-8")


def top_level(text: str, key: str) -> bool:
    return re.search(rf"^{re.escape(key)}:", text, re.MULTILINE) is not None


def form_labels(text: str) -> list[str]:
    """Label values of a top-level `labels:` entry, in list, inline or scalar form."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^labels:\s*(.*)$", line)
        if not match:
            continue
        inline = match.group(1).split("#", 1)[0].strip()
        if inline.startswith("["):
            return [v.strip().strip("'\"") for v in inline.strip("[]").split(",") if v.strip()]
        if inline:
            return [inline.strip("'\"")]
        values = []
        for follow in lines[index + 1 :]:
            item = re.match(r"^\s+-\s*(.+?)\s*$", follow)
            if item:
                values.append(item.group(1).strip("'\""))
            elif follow.strip() and not follow.lstrip().startswith("#"):
                break
        return values
    return []


def check_issue_form(report: Report, root: Path, name: str) -> None:
    text = read(root, name)
    if name.endswith("/config.yml"):
        report.check(
            re.search(r"^blank_issues_enabled:\s*false\s*$", text, re.MULTILINE) is not None,
            name,
            "blank_issues_enabled is false",
        )
        has_link = top_level(text, "contact_links") and any(
            "/discussions" in match for match in re.findall(r"^\s*-?\s*url:\s*(\S+)", text, re.M)
        )
        report.check(has_link, name, "contact_links has a /discussions URL")
        return
    for key in ("name", "description", "body"):
        report.check(top_level(text, key), name, f"top-level {key}")
    unknown = sorted(set(form_labels(text)) - INTAKE_LABELS)
    report.check(
        not unknown,
        name,
        f"labels are intake labels{' (undefined: ' + ', '.join(unknown) + ')' if unknown else ''}",
    )


def check_pr_template(report: Report, root: Path) -> None:
    text = read(root, PR_TEMPLATE)
    for key in EVIDENCE_KEYS:
        report.check(
            re.search(rf"^\s*{re.escape(key)}", text, re.MULTILINE) is not None,
            PR_TEMPLATE,
            f"evidence key {key}",
        )
    for needle in ("Signed-off-by", "AI assistance", "NOT RUN: <reason>"):
        report.check(needle in text, PR_TEMPLATE, f"contains {needle}")


def has_supported_table(text: str) -> bool:
    lines = text.splitlines()
    for index in range(len(lines) - 2):
        header = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
        if "|" not in lines[index] or "Version" not in header or "Supported" not in header:
            continue
        if not TABLE_SEPARATOR.match(lines[index + 1]) or "-" not in lines[index + 1]:
            continue
        row = lines[index + 2]
        if "|" in row and row.strip().strip("|").strip():
            return True
    return False


def check_documents(report: Report, root: Path, files: list[str]) -> None:
    for name in files:
        base = name.rsplit("/", 1)[-1]
        if name in ("CODE_OF_CONDUCT.md", "org-defaults/CODE_OF_CONDUCT.md"):
            text = read(root, name)
            for needle in ("Contributor Covenant", "version 2.1", CONDUCT_CONTACT):
                report.check(needle in text, name, f"contains {needle}")
        elif base == "SECURITY.md":
            text = read(root, name)
            report.check(
                "private vulnerability reporting" in text,
                name,
                "names private vulnerability reporting",
            )
            report.check(has_supported_table(text), name, "supported-versions table")
        elif name == "CONTRIBUTING.md":
            text = read(root, name)
            for needle in (
                "git commit -s",
                "git rebase --signoff",
                "Section 5",
                "developercertificate.org",
                "accepted",
                "regression test",
            ):
                report.check(needle in text, name, f"contains {needle}")


def check_placeholders(report: Report, root: Path, files: list[str], adopted: bool) -> None:
    for name in files:
        found = [match.group(0) for match in BRACES.finditer(read(root, name))]
        if adopted:
            report.check(
                not found, name, "no placeholders" + (f" (found {found[0]})" if found else "")
            )
        else:
            bad = [m for m in BRACES.findall(read(root, name)) if not UPPER_SNAKE.fullmatch(m)]
            report.check(not bad, name, "placeholders are {{UPPER_SNAKE}}")


def relative_links(text: str) -> list[str]:
    """Relative link targets outside fenced code, as the scanner reads them."""
    targets = []
    fence = ""
    for line in text.splitlines():
        marker = scan_root.FENCE.match(line)
        if marker:
            if not fence:
                fence = marker.group(1)[0] * len(marker.group(1))
            elif marker.group(1).startswith(fence):
                fence = ""
            continue
        if fence:
            continue
        for target in scan_root.link_targets(line, True):
            if scan_root.SCHEME.match(target) or target.startswith("#"):
                continue
            if scan_root.PLACEHOLDER.search(target):
                continue
            path = scan_root.target_path(target)
            if path:
                targets.append(path)
    return targets


def resolve(root: Path, name: str, link: str) -> Path:
    base = root if link.startswith("/") else (root / name).parent
    return Path(os.path.normpath(base / link.lstrip("/")))


def prepare_scan_tree(
    report: Report, root: Path, files: list[str], tmp: Path, adopted: bool
) -> None:
    """Copy the community files and add empty stand-ins for existing outside targets."""
    for name in files:
        target = tmp / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target)
    inside = {tmp / name for name in files}
    for name in files:
        if not name.endswith(".md"):
            continue
        for link in relative_links(read(root, name)):
            dest = resolve(root, name, link)
            if not dest.is_relative_to(root):
                continue
            relative = dest.relative_to(root)
            copied = tmp / relative
            if copied in inside or any(path.is_relative_to(copied) for path in inside):
                continue
            if not adopted:
                report.check(
                    False, name, f"link {link} leaves the community set; use a full https:// URL"
                )
            if dest.is_dir():
                copied.mkdir(parents=True, exist_ok=True)
            elif dest.exists():
                copied.parent.mkdir(parents=True, exist_ok=True)
                copied.touch()


def run_scan(
    report: Report,
    root: Path,
    files: list[str],
    adopted: bool,
    scanner: Path = SCANNER,
    timeout: float = SCAN_TIMEOUT,
) -> None:
    with tempfile.TemporaryDirectory(prefix="community-scan-") as raw:
        tmp = Path(raw) / "root"
        tmp.mkdir()
        prepare_scan_tree(report, root, files, tmp, adopted)
        try:
            done = subprocess.run(
                [sys.executable, str(scanner), str(tmp)],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            report.check(False, "scan", f"scanner error timed out after {timeout:g}s")
            return
        except OSError as error:
            report.check(False, "scan", f"scanner error {error}")
            return
    if done.returncode == 0:
        report.check(True, "scan", "scan_root.py passes")
    elif done.returncode == 1 and re.search(r"^scan failed: \d+ finding", done.stderr, re.M):
        findings = [line for line in done.stderr.splitlines() if re.match(r"^\S+:\d+: \[", line)]
        for line in findings or ["scan: findings"]:
            file_name, _, detail = line.partition(": ")
            report.check(False, file_name.rsplit(":", 1)[0], f"scan {detail or line}")
    else:
        detail = " ".join((done.stderr or done.stdout).split())[-200:]
        report.check(False, "scan", f"scanner error exit {done.returncode} {detail}".rstrip())


def run(root: Path, adopted: bool) -> int:
    report = Report()
    files = community_files(root, adopted)
    if not adopted:
        required = list(TOP_DOCS) + [PR_TEMPLATE, f"{ISSUE_DIR}/config.yml"]
        required += [f"{ISSUE_DIR}/bug.yml", f"{ISSUE_DIR}/feature.yml", *ORG_DOCS, ORG_PROFILE]
        for name in required:
            report.check(name in files, name, "present")
    for name in files:
        if name.startswith(ISSUE_DIR + "/"):
            check_issue_form(report, root, name)
    if PR_TEMPLATE in files:
        check_pr_template(report, root)
    check_documents(report, root, files)
    check_placeholders(report, root, files, adopted)
    run_scan(report, root, files, adopted)
    print(f"RESULT: {'FAIL' if report.failed else 'PASS'}")
    return 1 if report.failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("root", type=Path, help="template tree, or repository root with --adopted")
    parser.add_argument("--adopted", action="store_true", help="check a repository's adopted files")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"check refused: {args.root} is not a directory", file=sys.stderr)
        return 2
    return run(args.root.resolve(), args.adopted)


if __name__ == "__main__":
    sys.exit(main())
