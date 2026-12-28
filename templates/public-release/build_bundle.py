#!/usr/bin/env python3
"""Build the deterministic workflow bundle and release manifest from one reviewed commit.

Run from the source checkout. `check-image` and `add-image` are the publish job's two image
steps. Exit 0 on success, 1 when the build is refused and 2 on a
usage error.
"""

import argparse
import gzip
import hashlib
import io
import json
import posixpath
import re
import sys
import tarfile
import tempfile
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote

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
IMAGE_REPOSITORY = "ghcr.io/samata-ml/workflow-devcontainer"
IMAGE_MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"
# Bundle-set paths outside the skill directories; each must be tracked in the built commit.
BUNDLE_FILES = ("subagents/codebase-scout.md", "templates/public-release/install_workflow.py")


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


def link_spans(line: str) -> list[tuple[int, int]]:
    """Return the spans in `line` of the link targets that the broken-link scan examines."""
    # The scan drops code spans before matching, so match the same text and map back.
    removed = [match.span() for match in scan_root.CODE_SPAN.finditer(line)]
    kept = [i for i in range(len(line)) if not any(start <= i < end for start, end in removed)]
    text = "".join(line[i] for i in kept)
    matches = list(scan_root.INLINE_LINK.finditer(text))
    reference = scan_root.REFERENCE_LINK.match(text)
    if reference:
        matches.append(reference)
    spans = set()
    for match in matches:
        start, end = match.span(1)
        target = match.group(1)
        if target.startswith("<"):
            inner = target[1:-1]
            start += 1 + len(inner) - len(inner.lstrip())
            end = start + len(inner.strip())
        # A target split by a code span is left alone, so the scan still judges it.
        if start < end and kept[end - 1] - kept[start] == end - 1 - start:
            spans.add((kept[start], kept[end - 1] + 1))
    return sorted(spans)


def pinned_url(target: str, directory: str, present: set[str], tree: dict, commit: str) -> str:
    """Return the commit-pinned URL for `target`, or `target` itself when it must not change."""
    if (
        "?" in target
        or target.startswith("#")
        or scan_root.SCHEME.match(target)
        or scan_root.PLACEHOLDER.search(target)
    ):
        return target
    link = scan_root.target_path(target)
    if not link:
        return target
    base = "" if link.startswith("/") else directory
    path = posixpath.normpath(posixpath.join(base, link.lstrip("/")))
    if path in present or tree.get(path, ("",))[0] not in {*REGULAR_MODES, "120000"}:
        return target
    _, marker, fragment = target.partition("#")
    return (
        f"https://github.com/{REPOSITORY}/blob/{commit}/{quote(path, safe='/')}{marker}{fragment}"
    )


def rewrite_links(files: list[ExportFile], tree: dict, commit: str) -> list[ExportFile]:
    """Point Markdown links that leave the bundle at the same file in `commit` on GitHub.

    Only targets that are files of the commit change; a broken link stays for the scan.
    """
    present = set()
    for file in files:
        parts = file.path.split("/")
        present.update("/".join(parts[:depth]) for depth in range(1, len(parts) + 1))
    rewritten = []
    for file in files:
        try:
            text = file.content.decode("utf-8") if file.path.endswith(".md") else None
        except UnicodeDecodeError:
            text = None
        if text is None:
            rewritten.append(file)
            continue
        directory = posixpath.dirname(file.path)
        fence = ""
        lines = []
        for piece in text.splitlines(keepends=True):
            line = piece.splitlines()[0]
            ending = piece[len(line) :]
            marker = scan_root.FENCE.match(line)
            if marker:
                if not fence:
                    fence = marker.group(1)[0] * len(marker.group(1))
                elif marker.group(1).startswith(fence):
                    fence = ""
            if not (fence or marker):
                # Right to left, so earlier spans keep their positions.
                for start, end in reversed(link_spans(line)):
                    url = pinned_url(line[start:end], directory, present, tree, commit)
                    line = line[:start] + url + line[end:]
            lines.append(line + ending)
        rewritten.append(replace(file, content="".join(lines).encode("utf-8")))
    return rewritten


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
    files = rewrite_links(files, tree_entries(source), source)
    scan_files(files)
    mtime = int(git("show", "--no-patch", "--format=%ct", source))
    bundle = pack(files, skills, source, mtime)
    for path, content in (
        (bundle_path, bundle),
        (manifest_path, encode(release_manifest(source, bundle))),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def check_image_archive(path: Path, platform: str) -> None:
    """Refuse an OCI-layout archive that is not exactly one image manifest of `platform`."""
    with tarfile.open(path) as archive:

        def document(name: str) -> dict:
            return json.load(archive.extractfile(name))

        def blob(descriptor: dict) -> dict:
            return document("blobs/" + descriptor["digest"].replace(":", "/", 1))

        entries = document("index.json")["manifests"]
        # An attestation turns the entry into a nested index, or adds a second entry.
        if len(entries) != 1 or entries[0]["mediaType"] != IMAGE_MANIFEST_TYPE:
            raise ValueError(f"{path.name} must list exactly one image manifest: {entries}")
        config = blob(blob(entries[0])["config"])
    for source in (config, entries[0].get("platform", config)):
        found = f"{source['os']}/{source['architecture']}"
        if found != platform:
            raise ValueError(f"{path.name} holds a {found} image, not {platform}")


def add_image(manifest_path: Path, digest: str) -> None:
    """Record the signed image index in the release manifest."""
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError(f"not an image digest: {digest!r}")
    manifest = json.loads(manifest_path.read_bytes())
    if "image" in manifest:
        raise ValueError("the release manifest already records an image")
    manifest["image"] = {"reference": IMAGE_REPOSITORY, "digest": digest}
    manifest_path.write_bytes(encode(manifest))


def image_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-image", help="check one built OCI-layout archive")
    check.add_argument("--archive", required=True, type=Path)
    check.add_argument("--platform", required=True, choices=("linux/amd64", "linux/arm64"))
    record = commands.add_parser("add-image", help="record the image index digest")
    record.add_argument("--digest", required=True)
    record.add_argument("--release-manifest", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "check-image":
            check_image_archive(args.archive, args.platform)
        else:
            add_image(args.release_manifest, args.digest)
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError) as error:
        print(f"image refused: {error}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] in (["check-image"], ["add-image"]):
        return image_command(argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="full commit ID in the source checkout")
    parser.add_argument("--bundle", required=True, type=Path, help="bundle output file")
    parser.add_argument(
        "--release-manifest", required=True, type=Path, help="release manifest output file"
    )
    args = parser.parse_args(argv)
    try:
        build(args.source, args.bundle, args.release_manifest)
    except (OSError, ValueError) as error:
        print(f"bundle refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
