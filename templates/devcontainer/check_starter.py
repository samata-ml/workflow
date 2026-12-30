#!/usr/bin/env python3
"""Render a Dev Container starter with a pinned image, or check an adopting repository.

    check_starter.py render --template DIR --image REF --out DIR [--dockerfile]
    check_starter.py check REPOSITORY

`render` copies a starter into a new directory and replaces the image placeholder.
`check` refuses floating or unresolved image references, unsafe configuration and a setup
hook that is not a tracked file. Exit codes: 0 success, 1 refusal, 2 usage error.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

PLACEHOLDER = "@WORKFLOW_DEVCONTAINER_IMAGE@"
# registry[:port]/repository@sha256:<digest>, with no tag.
PINNED = re.compile(
    r"[a-z0-9]+(?:[.-][a-z0-9]+)*(?::[0-9]+)?"
    r"(?:/[a-z0-9]+(?:[._-]+[a-z0-9]+)*)+@sha256:[0-9a-f]{64}"
)
# A FROM line may keep a readable tag next to the digest; the digest alone selects the image.
PINNED_BASE = re.compile(r"[A-Za-z0-9._:/-]+@sha256:[0-9a-f]{64}")
# Anything else (mounts, features, environment, host-side hooks) needs its own review.
ALLOWED_KEYS = {
    "name",
    "image",
    "build",
    "containerUser",
    "remoteUser",
    "updateRemoteUserUID",
    "init",
    "runArgs",
    "postCreateCommand",
    "waitFor",
    "forwardPorts",
    "portsAttributes",
}
# The only keys and actions reviewed for one forwarded port.
PORT_ATTRIBUTES = {"label", "onAutoForward"}
AUTO_FORWARD = ("notify", "openBrowser", "openBrowserOnce", "openPreview", "silent", "ignore")
RUN_ARGS = ["--cap-drop=ALL", "--security-opt=no-new-privileges"]


class Refused(Exception):
    pass


def render(template: Path, image: str, out: Path, dockerfile: bool = False) -> None:
    if not PINNED.fullmatch(image):
        raise Refused(f"image must be registry/repository@sha256:<64 hex digits>: {image}")
    if out.exists():
        raise Refused(f"output already exists: {out}")
    config_path = template / ".devcontainer" / "devcontainer.json"
    if not config_path.is_file():
        raise Refused(f"not a starter: {config_path} is missing")
    example = template / ".devcontainer" / "Dockerfile.example"
    if dockerfile and not example.is_file():
        raise Refused(f"the starter has no {example.name}")
    shutil.copytree(template, out)
    target = out / ".devcontainer"
    for path in (target / "devcontainer.json", target / "Dockerfile.example"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace(PLACEHOLDER, image), encoding="utf-8")
    if dockerfile:
        (target / "Dockerfile.example").rename(target / "Dockerfile")
        config = json.loads((target / "devcontainer.json").read_text(encoding="utf-8"))
        del config["image"]
        config["build"] = {"dockerfile": "Dockerfile", "context": "."}
        (target / "devcontainer.json").write_text(
            json.dumps(config, indent="\t") + "\n", encoding="utf-8"
        )


def inside(repository: Path, path: Path, label: str) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(repository.resolve()):
        raise Refused(f"{label} leaves the repository: {path}")
    return resolved


def check_dockerfile(path: Path) -> None:
    if not path.is_file():
        raise Refused(f"Dockerfile is missing: {path}")
    stages: set[str] = set()
    found = False
    for line in path.read_text(encoding="utf-8").splitlines():
        words = line.split()
        if not words or words[0].upper() != "FROM":
            continue
        found = True
        arguments = [word for word in words[1:] if not word.startswith("--")]
        source = arguments[0] if arguments else ""
        if source not in stages and not PINNED_BASE.fullmatch(source):
            raise Refused(f"FROM is not pinned by digest: {line.strip()}")
        if len(arguments) == 3 and arguments[1].upper() == "AS":
            stages.add(arguments[2])
    if not found:
        raise Refused(f"no FROM line in {path}")


def check_ports(config: dict) -> None:
    ports: list[int] = []
    if "forwardPorts" in config:
        ports = config["forwardPorts"]
        # bool is an int subclass, so compare the exact type.
        if (
            not isinstance(ports, list)
            or not ports
            or not all(type(port) is int and 1 <= port <= 65535 for port in ports)
            or len(set(ports)) != len(ports)
        ):
            raise Refused("forwardPorts must be a list of distinct integers from 1 to 65535")
    if "portsAttributes" not in config:
        return
    attributes = config["portsAttributes"]
    if not isinstance(attributes, dict):
        raise Refused("portsAttributes must be an object")
    forwarded = {str(port) for port in ports}
    for port, values in attributes.items():
        name = f"portsAttributes.{port}"
        if port not in forwarded:
            raise Refused(f"{name} names a port that forwardPorts does not list")
        if not isinstance(values, dict):
            raise Refused(f"{name} must be an object")
        unknown = sorted(set(values) - PORT_ATTRIBUTES)
        if unknown:
            raise Refused(f"unreviewed settings: {', '.join(f'{name}.{key}' for key in unknown)}")
        if "label" in values:
            label = values["label"]
            if not isinstance(label, str) or not 0 < len(label) <= 64 or not label.isprintable():
                raise Refused(f"{name}.label must be 1 to 64 printable characters")
        if "onAutoForward" in values and values["onAutoForward"] not in AUTO_FORWARD:
            raise Refused(f"{name}.onAutoForward must be one of {', '.join(AUTO_FORWARD)}")


def check(repository: Path) -> None:
    folder = repository / ".devcontainer"
    try:
        config = json.loads((folder / "devcontainer.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"cannot read .devcontainer/devcontainer.json as JSON: {exc}") from exc
    if not isinstance(config, dict):
        raise Refused("devcontainer.json must be an object")
    unexpected = sorted(set(config) - ALLOWED_KEYS)
    if unexpected:
        raise Refused(f"unsafe or unreviewed settings: {', '.join(unexpected)}")
    if "${localEnv" in json.dumps(config):
        raise Refused("host environment variables must not be passed to the container")
    if config.get("runArgs") != RUN_ARGS:
        raise Refused(f"runArgs must be exactly {RUN_ARGS}")
    for key in ("containerUser", "remoteUser"):
        if config.get(key) != "vscode":
            raise Refused(f"{key} must be the unprivileged vscode user")
    check_ports(config)

    if ("image" in config) == ("build" in config):
        raise Refused("set exactly one of image and build")
    if "image" in config:
        if not PINNED.fullmatch(str(config["image"])):
            raise Refused(f"image is floating or unresolved: {config['image']}")
    else:
        build = config["build"]
        if not isinstance(build, dict) or not set(build) <= {"dockerfile", "context"}:
            raise Refused("build may set only dockerfile and context")
        inside(repository, folder / build.get("context", "."), "build context")
        check_dockerfile(inside(repository, folder / build.get("dockerfile", ""), "Dockerfile"))

    hook = config.get("postCreateCommand")
    if not isinstance(hook, str) or not re.fullmatch(r"[A-Za-z0-9._/-]+", hook):
        raise Refused("postCreateCommand must be the relative path of a tracked script")
    if hook.startswith("/"):
        raise Refused("postCreateCommand must be a relative path")
    inside(repository, repository / hook, "postCreateCommand")
    tracked = subprocess.run(
        ["git", "-C", str(repository), "ls-files", "--error-unmatch", "--", hook],
        capture_output=True,
        timeout=60,
        check=False,
    )
    if tracked.returncode != 0:
        raise Refused(f"postCreateCommand is not a tracked file: {hook}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="check_starter.py", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    rendering = commands.add_parser("render", help="copy a starter with a pinned image")
    rendering.add_argument("--template", type=Path, required=True)
    rendering.add_argument("--image", required=True)
    rendering.add_argument("--out", type=Path, required=True)
    rendering.add_argument("--dockerfile", action="store_true", help="use the thin child")
    checking = commands.add_parser("check", help="check an adopting repository")
    checking.add_argument("repository", type=Path)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        if args.command == "render":
            render(args.template, args.image, args.out, args.dockerfile)
        else:
            check(args.repository)
    except (Refused, OSError, subprocess.TimeoutExpired) as exc:
        print(f"check_starter: {exc}", file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
