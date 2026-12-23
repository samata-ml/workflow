#!/usr/bin/env python3
"""Build the deterministic workflow bundle and release manifest from one reviewed commit.

Run from the source checkout. Exit 0 on success, 1 when the build is refused and 2 on a
usage error.
"""

import argparse
import gzip
import hashlib
import io
import json
import re
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scan_root  # noqa: E402
from export_snapshot import REGULAR_MODES, ExportFile, export_files, git, tree_entries  # noqa: E402

REPOSITORY = "samata-ml/workflow"
SIGNER_IDENTITY = (
    f"https://github.com/{REPOSITORY}/.github/workflows/publish-workflow.yml@refs/heads/main"
)
SIGNER_ISSUER = "https://token.actions.githubusercontent.com"
BUNDLE_ASSET = "workflow-bundle.tar.gz"
ATTESTATION_ASSET = f"{BUNDLE_ASSET}.sigstore.json"
BUNDLE_MANIFEST = "bundle-manifest.json"
# Bundle-set paths outside the skill directories; each must be tracked in the built commit.
BUNDLE_FILES = ("subagents/codebase-scout.md",)


def bundle_skills(paths) -> set[str]:
    """Return the names of the `global-skills/<name>/` directories that hold a `SKILL.md`."""
    split = (path.split("/") for path in paths)
    return {
        parts[1]
        for parts in split
        if len(parts) == 3 and parts[0] == "global-skills" and parts[2] == "SKILL.md"
    }


def in_bundle_set(path: str, skills: set[str]) -> bool:
    parts = path.split("/")
    return path in BUNDLE_FILES or (
        len(parts) > 2 and parts[0] == "global-skills" and parts[1] in skills
    )


def export_bundle_set(source: str) -> tuple[list[ExportFile], set[str]]:
    """Export the bundle set of commit `source` through the reviewed snapshot exporter."""
    tree = tree_entries(source)
    skills = bundle_skills(tree)
    if not skills:
        raise ValueError("the commit has no global-skills/<name>/SKILL.md")
    missing = sorted(set(BUNDLE_FILES) - tree.keys())
    if missing:
        raise ValueError(f"the commit does not track bundle files: {missing!r}")
    manifest = {
        path: (
            {"action": "copy", "destination": path}
            if in_bundle_set(path, skills)
            else {"action": "omit", "reason": "outside the workflow bundle set"}
        )
        for path in tree
    }
    return export_files(source, manifest), skills


def scan_files(files: list[ExportFile]) -> None:
    """Write the export to a temporary root and refuse it on any scanner finding."""
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve()
        for file in files:
            output = root / file.path
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(file.content)
        findings = scan_root.scan_root(root)
    if findings:
        listing = "\n".join(str(finding) for finding in findings)
        raise ValueError(f"scan failed with {len(findings)} finding(s):\n{listing}")


def pack(files: list[ExportFile], skills: set[str], commit: str, mtime: int) -> bytes:
    """Return the gzip tar of `files` and their manifest, byte-identical for equal input."""
    entries = {}
    records = []
    for file in sorted(files, key=lambda item: item.path):
        if not in_bundle_set(file.path, skills) or file.mode not in REGULAR_MODES:
            raise ValueError(f"not a regular bundle-set file: {file.path!r} ({file.mode})")
        mode = REGULAR_MODES[file.mode]
        entries[file.path] = (mode, file.content)
        records.append(
            {
                "path": file.path,
                "sha256": hashlib.sha256(file.content).hexdigest(),
                "mode": f"{mode:04o}",
            }
        )
    manifest = {"version": 1, "repository": REPOSITORY, "commit": commit, "files": records}
    entries[BUNDLE_MANIFEST] = (0o644, encode(manifest))
    for path in list(entries):
        parts = path.split("/")
        for depth in range(1, len(parts)):
            entries["/".join(parts[:depth])] = (0o755, None)

    output = io.BytesIO()
    # An explicit empty name and mtime keep the output path and clock out of the gzip header.
    with gzip.GzipFile(filename="", mode="wb", mtime=0, fileobj=output) as compressed:
        with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for path, (mode, content) in sorted(entries.items()):
                info = tarfile.TarInfo(path)
                info.mode = mode
                info.mtime = mtime
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                if content is None:
                    info.type = tarfile.DIRTYPE
                    archive.addfile(info)
                else:
                    info.size = len(content)
                    archive.addfile(info, io.BytesIO(content))
    return output.getvalue()


def encode(document: object) -> bytes:
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def release_manifest(commit: str, bundle: bytes) -> dict[str, object]:
    return {
        "version": 1,
        "repository": REPOSITORY,
        "commit": commit,
        "bundle": {
            "asset": BUNDLE_ASSET,
            "sha256": hashlib.sha256(bundle).hexdigest(),
            "attestationAsset": ATTESTATION_ASSET,
        },
        "signer": {"identity": SIGNER_IDENTITY, "issuer": SIGNER_ISSUER},
    }


def build(source: str, bundle_path: Path, manifest_path: Path) -> None:
    """Build the bundle and release manifest for the full commit ID `source`."""
    if not re.fullmatch(r"[a-f0-9]{40}", source) or git("cat-file", "-t", source) != b"commit\n":
        raise ValueError("source must be a full Git commit ID")
    files, skills = export_bundle_set(source)
    scan_files(files)
    mtime = int(git("show", "--no-patch", "--format=%ct", source))
    bundle = pack(files, skills, source, mtime)
    for path, content in (
        (bundle_path, bundle),
        (manifest_path, encode(release_manifest(source, bundle))),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="full commit ID in the source checkout")
    parser.add_argument("--bundle", required=True, type=Path, help="bundle output file")
    parser.add_argument(
        "--release-manifest", required=True, type=Path, help="release manifest output file"
    )
    args = parser.parse_args()
    try:
        build(args.source, args.bundle, args.release_manifest)
    except (OSError, ValueError) as error:
        print(f"bundle refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
