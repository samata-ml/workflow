#!/usr/bin/env python3
"""Rehearse the exporter, prepare scanner fixtures, or rehearse a parentless clean root."""

import argparse
import calendar
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scan_root as scanner  # noqa: E402

EXPORTER = Path(__file__).with_name("export_snapshot.py").resolve()
FROZEN_STATUSES = {"ready", "implemented", "archived"}
STATUS = re.compile(r"^\*\*Status:\*\*\s+([a-z-]+)", re.MULTILINE)
AUTHOR = re.compile(r"^([^<>]+?) <([^<>\s]+)>$")
DATE = "%Y-%m-%dT%H:%M:%SZ"
OID = re.compile(r"[a-f0-9]{40}|[a-f0-9]{64}")
NOTICES = (
    ("licence", ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING")),
    ("notice", ("NOTICE",)),
)
MODES = {"AGENTS.md": "100644", "README.md": "100644", "CLAUDE.md": "120000", "helper.sh": "100755"}


def run(
    repository: Path, environment: dict[str, str], *args: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, cwd=repository, env=environment, capture_output=True, text=True, check=False
    )


def git(repository: Path, environment: dict[str, str], *args: str) -> str:
    result = run(repository, environment, "git", *args)
    if result.returncode:
        raise ValueError(f"fixture git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def rehearse(root: Path) -> None:
    if root.is_symlink() or not root.is_dir() or next(root.iterdir(), None):
        raise ValueError("fixture root must be an existing, empty, non-symlink directory")
    root = root.resolve()
    for args in (("--show-toplevel",), ("--path-format=absolute", "--git-common-dir")):
        private_dir = Path(
            subprocess.check_output(["git", "rev-parse", *args], text=True).rstrip("\n")
        ).resolve()
        if root.is_relative_to(private_dir):
            raise ValueError("fixture root must be outside the private checkout and Git directory")

    source = root / "source"
    source.mkdir()
    template = root / "empty-template"
    template.mkdir()
    config = root / "empty-gitconfig"
    config.touch()
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(config), GIT_TERMINAL_PROMPT="0"
    )
    git(source, environment, "init", "--initial-branch=main", f"--template={template}")
    git(source, environment, "config", "--local", "user.name", "Release Fixture")
    git(source, environment, "config", "--local", "user.email", "release-fixture@example.invalid")

    (source / "AGENTS.md").write_text("# Fixture\n", encoding="utf-8")
    (source / "README.md").write_text(
        "# Test export\n\n[Fixture instructions](AGENTS.md#fixture)\n", encoding="utf-8"
    )
    (source / "CLAUDE.md").symlink_to("AGENTS.md")
    helper = source / "helper.sh"
    helper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    helper.chmod(0o755)
    manifest_path = root / "fixture-manifest.json"
    manifest = {name: {"action": "copy", "destination": name} for name in MODES}

    def commit() -> str:
        git(source, environment, "add", "--", "AGENTS.md", "README.md", "CLAUDE.md", "helper.sh")
        git(source, environment, "commit", "-m", "Record synthetic fixture")
        return git(source, environment, "rev-parse", "HEAD")

    def export(commit_id: str, folder: str, mapping: dict, expected_error: str = "") -> Path:
        destination = root / folder
        destination.mkdir()
        manifest_path.write_text(json.dumps(mapping), encoding="utf-8")
        result = run(
            source,
            environment,
            sys.executable,
            str(EXPORTER),
            "--source",
            commit_id,
            "--destination",
            str(destination),
            "--manifest",
            str(manifest_path),
        )
        if expected_error:
            if (
                result.returncode != 1
                or expected_error not in result.stderr
                or any(destination.iterdir())
            ):
                raise ValueError(
                    f"{folder}: expected refusal before materialisation: {expected_error}"
                )
            print(f"PASS {folder}: refused before materialisation")
            return destination
        if result.returncode:
            raise ValueError(f"{folder}: export failed: {result.stderr.strip()}")
        report = json.loads(result.stdout)
        expected = {}
        for name, entry in mapping.items():
            path = destination / entry["destination"]
            if MODES[name] == "120000":
                content = os.fsencode(path.readlink())
                original = os.fsencode((source / name).readlink())
            else:
                content = path.read_bytes()
                original = (source / name).read_bytes()
                mode = "100755" if path.stat().st_mode & 0o111 else "100644"
                if mode != MODES[name]:
                    raise ValueError(f"{folder}: exported mode changed: {path.name}")
            if content != original:
                raise ValueError(f"{folder}: exported content changed: {path.name}")
            expected[entry["destination"]] = (MODES[name], hashlib.sha256(original).hexdigest())
        seen = {entry["path"]: (entry["mode"], entry["sha256"]) for entry in report["files"]}
        if report["source"] != commit_id or seen != expected:
            raise ValueError(f"{folder}: exported inventory differs from the fixture")
        print(f"PASS {folder}: verified inventory, modes and symlink")
        return destination

    good_commit = commit()
    export(good_commit, "scanner-clean", manifest)
    scanner_reject = export(good_commit, "scanner-reject", manifest)
    export(
        good_commit,
        "unlisted-source",
        {name: entry for name, entry in manifest.items() if name != "README.md"},
        "manifest coverage mismatch",
    )
    export(
        good_commit,
        "destination-collision",
        {**manifest, "README.md": {"action": "copy", "destination": "agents.md"}},
        "duplicate export destination",
    )
    (source / "CLAUDE.md").unlink()
    (source / "CLAUDE.md").symlink_to("../outside.md")
    export(commit(), "escaping-link", manifest, "unsafe copied symlink")

    (scanner_reject / "broken.md").write_text(
        "# Broken fixture\n\n[Missing](missing.md)\n", encoding="utf-8"
    )
    synthetic_secret = "ghp_" + "Z18q7PKn5xL3b2XaSVet49u6RT0NmcD8jk4H"
    (scanner_reject / "fixture.env").write_text(
        f"GITHUB_TOKEN={synthetic_secret}\n", encoding="utf-8"
    )
    print(f"Fixture source commit: {good_commit}")


def isolated_environment() -> dict[str, str]:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update(
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0"
    )
    return environment


def source_git(repository: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=repository,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise ValueError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def store_git(store: Path, environment: dict[str, str], *args: str, data: bytes = b"") -> str:
    result = subprocess.run(
        ["git", "--no-replace-objects", *args],
        env={**environment, "GIT_DIR": str(store)},
        input=data,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"git {args[0]} failed: {detail}")
    return result.stdout.decode("utf-8").strip()


def check_destination(repository: Path, destination: Path) -> Path:
    if destination.is_symlink() or not destination.is_dir() or next(destination.iterdir(), None):
        raise ValueError("destination must be an existing, empty, non-symlink directory")
    destination = destination.resolve()
    for args in (("--show-toplevel",), ("--path-format=absolute", "--git-common-dir")):
        private_dir = Path(source_git(repository, "rev-parse", *args)).resolve()
        if destination.is_relative_to(private_dir):
            raise ValueError("destination must be outside the source checkout and Git directory")
    return destination


def check_transfers(repository: Path, source: str, transfers: Path) -> list[dict]:
    data = json.loads(transfers.read_text(encoding="utf-8"))
    entries = data.get("plans") if isinstance(data, dict) else data
    if not isinstance(entries, list) or not entries:
        raise ValueError("the transfer manifest must list plans, as a list or under 'plans'")
    for entry in entries:
        name = entry.get("source") if isinstance(entry, dict) else None
        if not isinstance(name, str):
            raise ValueError("every transfer entry needs a 'source' plan path")
        try:
            text = source_git(repository, "show", f"{source}:{name}")
        except ValueError as error:
            raise ValueError(f"transferred plan is not at the source commit: {name}") from error
        status = STATUS.search(text)
        if not status:
            raise ValueError(f"transferred plan has no Status line at the source commit: {name}")
        if status.group(1) in FROZEN_STATUSES:
            raise ValueError(
                f"transferred plan is at {status.group(1)}, so it may not transfer: {name}"
            )
        recorded = entry.get("source_blob")
        if recorded is not None and recorded != source_git(
            repository, "rev-parse", f"{source}:{name}"
        ):
            raise ValueError(f"transfer manifest source blob differs from the source: {name}")
    return entries


def build_root(
    repository: Path,
    destination: Path,
    source: str,
    manifest: Path,
    author: str,
    date: str,
    message: str,
    transfers: Path | None = None,
    private_paths: list[str] | None = None,
) -> dict[str, str]:
    """Export the source commit and commit its tree as one parentless root."""
    if not OID.fullmatch(source) or source_git(repository, "cat-file", "-t", source) != "commit":
        raise ValueError("source must be a full Git commit ID")
    identity = AUTHOR.match(author)
    if not identity:
        raise ValueError("author must be 'Name <email>'")
    try:
        stamp = f"{calendar.timegm(datetime.datetime.strptime(date, DATE).timetuple())} +0000"
    except ValueError as error:
        raise ValueError("date must be ISO 8601 UTC, such as 2026-01-05T09:00:00Z") from error
    if not message.strip():
        raise ValueError("message must not be empty")
    destination = check_destination(repository, destination)
    if not manifest.is_file():
        raise ValueError("manifest must be an existing file")
    transferred = check_transfers(repository, source, transfers) if transfers else []

    export = destination / "export"
    export.mkdir()
    result = subprocess.run(
        [
            sys.executable,
            str(EXPORTER),
            "--source",
            source,
            "--destination",
            str(export),
            "--manifest",
            str(manifest),
        ],
        cwd=repository,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.strip() or "export failed")
    report = json.loads(result.stdout)
    if report["source"] != source:
        raise ValueError("the export names a different source commit")
    inventory = report["files"]
    paths = {entry["path"] for entry in inventory}
    for label, names in NOTICES:
        if not paths & set(names):
            raise ValueError(f"the root has no {label} file: expected one of {', '.join(names)}")
    findings = scanner.scan_root(export, private_paths)
    if findings:
        listed = "\n".join(str(finding) for finding in findings[:20])
        raise ValueError(f"scan found {len(findings)} finding(s):\n{listed}")

    environment = isolated_environment()
    store = destination / "root.git"
    init = subprocess.run(
        ["git", "init", "--bare", "--quiet", "--initial-branch=main", "--template=", str(store)],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    if init.returncode:
        raise ValueError(f"git init failed: {init.stderr.strip()}")
    manifest_blob = store_git(
        store, environment, "hash-object", "-w", "--stdin", data=manifest.read_bytes()
    )
    oids = {}
    lines = []
    for entry in sorted(inventory, key=lambda item: item["path"]):
        path = export / entry["path"]
        content = os.fsencode(path.readlink()) if entry["mode"] == "120000" else path.read_bytes()
        oid = store_git(store, environment, "hash-object", "-w", "--stdin", data=content)
        oids[entry["path"]] = (entry["mode"], oid)
        lines.append(f"{entry['mode']} {oid}\t{entry['path']}\n")
    index = store / "rehearsal-index"
    indexed = {**environment, "GIT_INDEX_FILE": str(index)}
    store_git(store, indexed, "update-index", "--add", "--index-info", data="".join(lines).encode())
    tree = store_git(store, indexed, "write-tree")
    index.unlink()
    committed = {
        **environment,
        "GIT_AUTHOR_NAME": identity.group(1),
        "GIT_AUTHOR_EMAIL": identity.group(2),
        "GIT_AUTHOR_DATE": stamp,
        "GIT_COMMITTER_NAME": identity.group(1),
        "GIT_COMMITTER_EMAIL": identity.group(2),
        "GIT_COMMITTER_DATE": stamp,
    }
    root_commit = store_git(store, committed, "commit-tree", tree, "-m", message)
    store_git(store, environment, "update-ref", "refs/heads/main", root_commit)

    listing = store_git(store, environment, "ls-tree", "-r", "--full-tree", root_commit)
    rooted = {}
    for row in listing.splitlines():
        header, name = row.split("\t", 1)
        mode, _, oid = header.split()
        rooted[name] = (mode, oid)
    if rooted != oids:
        raise ValueError("the root tree differs from the exported manifest inventory")
    if store_git(store, environment, "rev-list", "--parents", "--max-count=2", root_commit) != (
        root_commit
    ):
        raise ValueError("the root commit has a parent")
    for entry in transferred:
        name, blob = entry.get("root"), entry.get("root_blob")
        if name is not None and (name not in oids or (blob is not None and blob != oids[name][1])):
            raise ValueError(f"the root does not match the transfer manifest: {name}")
    return {
        "source": source,
        "manifest_blob": manifest_blob,
        "tree": tree,
        "root_commit": root_commit,
    }


def rehearse_clean_root(root: Path) -> None:
    """Rehearse the clean root on a synthetic repository and its expected refusals."""
    if root.is_symlink() or not root.is_dir() or next(root.iterdir(), None):
        raise ValueError("fixture root must be an existing, empty, non-symlink directory")
    root = root.resolve()
    checkout = Path.cwd()
    for args in (("--show-toplevel",), ("--path-format=absolute", "--git-common-dir")):
        private_dir = Path(source_git(checkout, "rev-parse", *args)).resolve()
        if root.is_relative_to(private_dir):
            raise ValueError("fixture root must be outside the private checkout and Git directory")

    environment = isolated_environment()
    source = root / "source"
    source.mkdir()
    git(source, environment, "init", "--initial-branch=main", "--template=")
    git(source, environment, "config", "--local", "user.name", "Release Fixture")
    git(source, environment, "config", "--local", "user.email", "release-fixture@example.invalid")
    files = {
        "LICENSE": "Fixture licence text\n",
        "NOTICE": "Fixture notice text\n",
        "AGENTS.md": "# Fixture\n",
        "README.md": "# Fixture\n\n[Instructions](AGENTS.md#fixture)\n",
        "plan.md": "# Plan\n\n**Status:** draft\n",
    }
    for name, text in files.items():
        (source / name).write_text(text, encoding="utf-8")
    (source / "CLAUDE.md").symlink_to("AGENTS.md")
    helper = source / "helper.sh"
    helper.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    helper.chmod(0o755)

    def commit(*names: str) -> str:
        git(source, environment, "add", "--", *names)
        git(source, environment, "commit", "-m", "Record synthetic fixture")
        return git(source, environment, "rev-parse", "HEAD")

    tracked = [*files, "CLAUDE.md", "helper.sh"]
    good = commit(*tracked)
    manifest = {name: {"action": "copy", "destination": name} for name in tracked}
    manifest_path = root / "fixture-manifest.json"
    transfers_path = root / "fixture-transfers.json"
    transfers_path.write_text(json.dumps({"plans": [{"source": "plan.md"}]}), encoding="utf-8")

    def run(folder: str, commit_id: str, mapping: dict, *, expected: str = "", **options) -> dict:
        manifest_path.write_text(json.dumps(mapping), encoding="utf-8")
        destination = root / folder
        destination.mkdir()
        arguments = dict(
            author="Release Fixture <release-fixture@example.invalid>",
            date="2026-01-05T09:00:00Z",
            message="Release fixture root",
        )
        try:
            record = build_root(
                source, destination, commit_id, manifest_path, **arguments, **options
            )
        except ValueError as error:
            if not expected or expected not in str(error):
                raise ValueError(f"{folder}: unexpected result: {error}") from error
            print(f"PASS {folder}: refused: {expected}")
            return {}
        if expected:
            raise ValueError(f"{folder}: expected a refusal: {expected}")
        return record

    record = run("clean-root", good, manifest, transfers=transfers_path)
    repeat = run("clean-root-repeat", good, manifest, transfers=transfers_path)
    if record != repeat:
        raise ValueError("the same inputs gave a different root")
    print(f"PASS clean-root: one parentless commit {record['root_commit']}")
    try:
        build_root(
            source,
            root / "clean-root",
            good,
            manifest_path,
            "Release Fixture <release-fixture@example.invalid>",
            "2026-01-05T09:00:00Z",
            "Release fixture root",
        )
    except ValueError as error:
        if "empty" not in str(error):
            raise
        print("PASS nonempty-destination: refused")
    else:
        raise ValueError("a nonempty destination was accepted")
    run(
        "unlisted-source",
        good,
        {name: rule for name, rule in manifest.items() if name != "README.md"},
        expected="manifest coverage mismatch",
    )
    run(
        "missing-notice",
        good,
        {**manifest, "NOTICE": {"action": "omit", "reason": "Fixture omission."}},
        expected="no notice file",
    )
    (source / "plan.md").write_text("# Plan\n\n**Status:** ready\n", encoding="utf-8")
    run("ready-transfer", commit("plan.md"), manifest, transfers=transfers_path, expected="ready")
    (source / "plan.md").write_text("# Plan\n\n**Status:** draft\n", encoding="utf-8")
    token = "ghp_" + "Z18q7PKn5xL3b2XaSVet49u6RT0NmcD8jk4H"
    (source / "fixture.env").write_text(f"GITHUB_TOKEN={token}\n", encoding="utf-8")
    run(
        "scan-finding",
        commit("plan.md", "fixture.env"),
        {**manifest, "fixture.env": {"action": "copy", "destination": "fixture.env"}},
        expected="scan found 1 finding",
    )
    print(f"Fixture source commit: {good}")
    print(json.dumps(record, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root", type=Path, help="existing empty directory outside the private checkout"
    )
    parser.add_argument("--mode", choices=("snapshot", "clean-root"), default="snapshot")
    parser.add_argument("--source", help="clean-root: full source commit ID")
    parser.add_argument("--manifest", type=Path, help="clean-root: reviewed root manifest")
    parser.add_argument("--author", help="clean-root: 'Name <email>' for the root commit")
    parser.add_argument("--date", help="clean-root: ISO 8601 UTC date, e.g. 2026-01-05T09:00:00Z")
    parser.add_argument("--message", help="clean-root: root commit message")
    parser.add_argument("--transfers", type=Path, help="clean-root: private transfer manifest")
    parser.add_argument(
        "--private-path", action="append", default=[], help="clean-root: private prefix to scan"
    )
    args = parser.parse_args()
    real = {
        "--source": args.source,
        "--manifest": args.manifest,
        "--author": args.author,
        "--date": args.date,
        "--message": args.message,
    }
    optional = (args.transfers, args.private_path)
    try:
        if args.mode == "snapshot":
            if any(value is not None for value in real.values()) or any(optional):
                raise ValueError("these options need --mode clean-root")
            rehearse(args.root)
        elif all(value is None for value in real.values()) and not any(optional):
            rehearse_clean_root(args.root)
        else:
            missing = [name for name, value in real.items() if value is None]
            if missing:
                raise ValueError(f"the real-root form also needs {', '.join(missing)}")
            record = build_root(
                Path.cwd(),
                args.root,
                args.source,
                args.manifest,
                args.author,
                args.date,
                args.message,
                args.transfers,
                args.private_path,
            )
            print(json.dumps(record, indent=2))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"fixture failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
