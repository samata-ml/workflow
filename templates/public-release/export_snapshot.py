#!/usr/bin/env python3
"""Export an explicitly reviewed commit into an empty standalone directory."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

MANIFEST = "templates/public-release/manifest.json"
REGULAR_MODES = {"100644": 0o644, "100755": 0o755}


@dataclass(frozen=True)
class ExportFile:
    path: str
    mode: str
    content: bytes


def git(*args: str) -> bytes:
    result = subprocess.run(
        ["git", "--no-replace-objects", *args], capture_output=True, check=False
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"git {args[0]} failed: {detail}")
    return result.stdout


def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"duplicate manifest key: {key!r}")
        fields[key] = value
    return fields


def tree_entries(source: str) -> dict[str, tuple[str, str, str]]:
    entries = {}
    for entry in git("ls-tree", "-r", "-z", "--full-tree", source).split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        mode, kind, oid = header.decode("ascii").split()
        entries[name.decode("utf-8")] = (mode, kind, oid)
    return entries


def path_key(destination: str) -> tuple[str, ...]:
    parts = destination.split("/")
    key = tuple(unicodedata.normalize("NFC", part).casefold() for part in parts)
    for part, folded in zip(parts, key, strict=True):
        if (
            folded in {"", ".", "..", ".git"}
            or part.endswith((" ", "."))
            or any(char in "\\:" or unicodedata.category(char) in {"Cc", "Cf"} for char in part)
        ):
            raise ValueError(f"unsafe export path: {destination!r}")
    return key


def export_files(source: str, manifest: object) -> list[ExportFile]:
    if not isinstance(manifest, dict):
        raise ValueError("the manifest must be an object keyed by tracked source path")

    tree = tree_entries(source)
    missing = tree.keys() - manifest.keys()
    extra = manifest.keys() - tree.keys()
    if missing or extra:
        raise ValueError(
            f"manifest coverage mismatch: missing {sorted(missing)!r}, extra {sorted(extra)!r}"
        )

    copied = {}
    directories = {}
    for name in sorted(tree):
        rule = manifest[name]
        if not isinstance(rule, dict):
            raise ValueError(f"manifest rule must be an object: {name!r}")

        if rule.get("action") == "omit":
            reason = rule.get("reason")
            if (
                rule.keys() != {"action", "reason"}
                or not isinstance(reason, str)
                or not reason.strip()
            ):
                raise ValueError(
                    f"omit rule requires only an action and a nonempty reason: {name!r}"
                )
            continue

        destination = rule.get("destination")
        if (
            rule.get("action") != "copy"
            or rule.keys() != {"action", "destination"}
            or not isinstance(destination, str)
        ):
            raise ValueError(f"copy rule requires only an action and a destination: {name!r}")
        key = path_key(destination)
        if key in copied:
            raise ValueError(f"duplicate export destination: {destination!r}")
        parts = destination.split("/")
        for depth in range(1, len(key)):
            prefix = "/".join(parts[:depth])
            if directories.setdefault(key[:depth], prefix) != prefix:
                raise ValueError(f"directory spelling collision: {destination!r}")
        mode, kind, oid = tree[name]
        if kind != "blob" or mode not in {*REGULAR_MODES, "120000"}:
            raise ValueError(f"unsupported copied Git entry: {name!r} ({mode} {kind})")
        copied[key] = (destination, mode, oid)

    files = []
    for key, (destination, mode, oid) in copied.items():
        if any(key[:depth] in copied for depth in range(1, len(key))):
            raise ValueError(f"file/directory destination collision: {destination!r}")
        content = git("cat-file", "blob", oid)
        if mode == "120000":
            target = copied.get(("agents.md",))
            if (
                destination != "CLAUDE.md"
                or content != b"AGENTS.md"
                or target is None
                or target[0] != "AGENTS.md"
                or target[1] not in REGULAR_MODES
            ):
                raise ValueError(f"unsafe copied symlink: {destination!r}")
        files.append(ExportFile(destination, mode, content))
    return sorted(files, key=lambda file: file.path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="full commit ID in the source checkout")
    parser.add_argument("--destination", required=True, type=Path, help="existing empty directory")
    parser.add_argument("--manifest", type=Path, help="separately approved override manifest")
    args = parser.parse_args()

    try:
        source = args.source
        if (
            not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", source)
            or git("cat-file", "-t", source) != b"commit\n"
        ):
            raise ValueError("source must be a full Git commit ID")
        destination = args.destination
        if (
            destination.is_symlink()
            or not destination.is_dir()
            or next(destination.iterdir(), None)
        ):
            raise ValueError("destination must be an existing, empty, non-symlink directory")
        destination = destination.resolve()
        for root_args in (("--show-toplevel",), ("--path-format=absolute", "--git-common-dir")):
            root = Path(git("rev-parse", *root_args).decode("utf-8").rstrip("\n")).resolve()
            if destination.is_relative_to(root):
                raise ValueError(
                    "destination must be outside the source checkout and Git directory"
                )

        manifest_bytes = (
            args.manifest.read_bytes()
            if args.manifest
            else git("cat-file", "blob", f"{source}:{MANIFEST}")
        )
        manifest = json.loads(manifest_bytes, object_pairs_hook=unique_fields)
        files = export_files(source, manifest)
        for file in files:
            output = destination / file.path
            output.parent.mkdir(parents=True, exist_ok=True)
            if file.mode == "120000":
                output.symlink_to("AGENTS.md")
            else:
                with output.open("xb") as stream:
                    stream.write(file.content)
                output.chmod(REGULAR_MODES[file.mode])

        inventory = [
            {
                "path": file.path,
                "mode": file.mode,
                "sha256": hashlib.sha256(file.content).hexdigest(),
            }
            for file in files
        ]
        print(json.dumps({"source": source, "files": inventory}, indent=2, ensure_ascii=False))
    except (OSError, ValueError) as error:
        print(f"export refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
