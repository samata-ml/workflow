#!/usr/bin/env python3
"""Install, resolve and lock the workflow container toolchain (standard library only).

Exactly one mode:
  --locked     --inputs <file> --lock <file> --platform <p> --report <out>
  --resolve    --inputs <file> --platform <p> --report <out>
  --check      --lock <file> --platform <p>
  --compare    --lock <file> --report <file>
  --write-lock --inputs <file> --report <block> --report <block> --out <file>

`--locked` and `--resolve` run inside the image build, after install-toolchain.sh.
Exit 0 success, 2 usage error, 1 any other failure.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

FORMAT = 1
PLATFORMS = ("linux/amd64", "linux/arm64")
TOOLS = ("bun", "node", "dprint", "ruff")
MODES = ("locked", "resolve")
BLOCK_HEADER = re.compile(r"workflow-toolchain-resolution v1 (\S+) sha256=([0-9a-f]{64})")
SHA256 = re.compile(r"[0-9a-f]{64}")
BASE_REFERENCE = re.compile(
    r"[a-z0-9.-]+\.[a-z]+/[a-z0-9._/-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}"
)
SNAPSHOT = re.compile(r"\d{8}T\d{6}Z")
APT_NAME = re.compile(r"[a-z0-9][a-z0-9+.-]+")
APT_VERSION = re.compile(r"[0-9][A-Za-z0-9.+~:-]*")
TOOL_VERSION = re.compile(r"\d+\.\d+\.\d+")
DOWNLOAD_TIMEOUT = 120
APT_TIMEOUT = 1800
DPKG_FORMAT = "${db:Status-Status}\t${Package}\t${Version}\n"
BASELINE = "/opt/workflow-toolchain/base-packages.tsv"


class ToolchainError(Exception):
    """A refused input or a failed install step (exit code 1)."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise ToolchainError(message)


def require_keys(value: object, keys: tuple[str, ...], where: str) -> None:
    require(isinstance(value, dict), f"{where}: expected an object")
    missing = sorted(set(keys) - set(value))
    extra = sorted(set(value) - set(keys))
    require(not missing, f"{where}: missing {', '.join(missing)}")
    require(not extra, f"{where}: unexpected {', '.join(extra)}")


def require_match(value: object, pattern: re.Pattern, where: str) -> None:
    require(
        isinstance(value, str) and pattern.fullmatch(value), f"{where}: invalid value {value!r}"
    )


def require_https(url: object, where: str) -> None:
    parsed = urllib.parse.urlsplit(url) if isinstance(url, str) else None
    require(
        parsed is not None and parsed.scheme == "https" and parsed.netloc,
        f"{where}: URL is not HTTPS: {url!r}",
    )


def validate_pin_source(data: dict, where: str) -> None:
    require(data.get("format") == FORMAT, f"{where}: format must be {FORMAT}")
    require_match(data.get("base"), BASE_REFERENCE, f"{where}.base")
    require_match(data.get("debianSnapshot"), SNAPSHOT, f"{where}.debianSnapshot")


def validate_inputs(data: object) -> dict:
    require_keys(data, ("format", "base", "debianSnapshot", "apt", "artifacts"), "inputs")
    validate_pin_source(data, "inputs")
    names = data["apt"]
    require(isinstance(names, list) and names, "inputs.apt: expected a list of package names")
    for name in names:
        require_match(name, APT_NAME, "inputs.apt")
    require(len(set(names)) == len(names), "inputs.apt: repeated package name")
    require("python3" in names, "inputs.apt: python3 is required")
    require_keys(data["artifacts"], TOOLS, "inputs.artifacts")
    for tool, entry in data["artifacts"].items():
        where = f"inputs.artifacts.{tool}"
        require_keys(entry, ("version", "url"), where)
        require_match(entry["version"], TOOL_VERSION, f"{where}.version")
        require_keys(entry["url"], PLATFORMS, f"{where}.url")
        for platform, url in entry["url"].items():
            require_https(url, f"{where}.url.{platform}")
    return data


def validate_platform_pins(entry: dict, where: str) -> None:
    apt = entry["apt"]
    require(isinstance(apt, dict) and apt, f"{where}.apt: expected package versions")
    for name, version in apt.items():
        require_match(name, APT_NAME, f"{where}.apt")
        require_match(version, APT_VERSION, f"{where}.apt.{name}")
    require_keys(entry["artifacts"], TOOLS, f"{where}.artifacts")
    for tool, pin in entry["artifacts"].items():
        label = f"{where}.artifacts.{tool}"
        require_keys(pin, ("version", "url", "sha256"), label)
        require_match(pin["version"], TOOL_VERSION, f"{label}.version")
        require_https(pin["url"], f"{label}.url")
        require_match(pin["sha256"], SHA256, f"{label}.sha256")


def validate_lock(data: object, inputs_bytes: bytes | None = None) -> dict:
    """Validate a lock, and its agreement with the inputs file when its bytes are given."""
    require_keys(data, ("format", "inputsSha256", "base", "debianSnapshot", "platforms"), "lock")
    validate_pin_source(data, "lock")
    require_match(data["inputsSha256"], SHA256, "lock.inputsSha256")
    require_keys(data["platforms"], PLATFORMS, "lock.platforms")
    for platform, entry in data["platforms"].items():
        require_keys(entry, ("apt", "artifacts"), f"lock.{platform}")
        validate_platform_pins(entry, f"lock.{platform}")
    if inputs_bytes is None:
        return data
    inputs = validate_inputs(parse_json(inputs_bytes, "inputs"))
    require(
        data["inputsSha256"] == hashlib.sha256(inputs_bytes).hexdigest(),
        "lock.inputsSha256 does not match the inputs file",
    )
    for key in ("base", "debianSnapshot"):
        require(data[key] == inputs[key], f"lock.{key} does not match the inputs file")
    for platform, entry in data["platforms"].items():
        missing = sorted(set(inputs["apt"]) - set(entry["apt"]))
        require(not missing, f"lock.{platform}.apt: missing {', '.join(missing)}")
        for tool, pin in entry["artifacts"].items():
            source = inputs["artifacts"][tool]
            require(
                pin["version"] == source["version"] and pin["url"] == source["url"][platform],
                f"lock.{platform}.artifacts.{tool} does not match the inputs file",
            )
    return data


def validate_report(data: object) -> dict:
    keys = ("format", "platform", "inputsSha256", "base", "debianSnapshot", "apt", "artifacts")
    require_keys(data, keys, "report")
    validate_pin_source(data, "report")
    require(data["platform"] in PLATFORMS, f"report: unknown platform {data['platform']!r}")
    require_match(data["inputsSha256"], SHA256, "report.inputsSha256")
    validate_platform_pins(data, "report")
    return data


def check_ci_versions(inputs: dict, expected: dict[str, str]) -> None:
    """Refuse inputs whose tool versions differ from the CI workflow's."""
    for tool, version in expected.items():
        actual = inputs["artifacts"][tool]["version"]
        require(actual == version, f"{tool} {actual} in the inputs differs from CI {version}")


def parse_json(raw: bytes | str, where: str) -> object:
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise ToolchainError(f"{where}: invalid JSON: {exc}") from exc


def read_bytes(path: str, label: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise ToolchainError(f"{label} missing or unreadable: {path}: {exc.strerror}") from exc


def installed_packages() -> dict[str, str]:
    result = subprocess.run(
        ["dpkg-query", "-W", "-f", DPKG_FORMAT],
        capture_output=True,
        text=True,
        check=True,
        timeout=APT_TIMEOUT,
    )
    return parse_packages(result.stdout)


def parse_packages(text: str) -> dict[str, str]:
    packages = {}
    for line in text.splitlines():
        status, name, version = line.split("\t")
        if status == "installed":
            packages[name] = version
    return packages


def apt_install(specs: list[str]) -> None:
    subprocess.run(
        ["apt-get", "install", "--yes", "--no-install-recommends", *specs],
        env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"},
        check=True,
        timeout=APT_TIMEOUT,
    )


def download(url: str, destination: Path) -> None:
    """Fetch `url` over HTTPS within one overall deadline, without retry."""
    deadline = time.monotonic() + DOWNLOAD_TIMEOUT
    with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as response:
        require_https(response.geturl(), "redirect")
        with open(destination, "wb") as handle:
            while chunk := response.read(1 << 20):
                require(time.monotonic() <= deadline, f"download timed out: {url}")
                handle.write(chunk)


def sha256_file(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def fetch_artifacts(pins: dict[str, dict], directory: Path) -> dict[str, str]:
    """Download every artifact into `directory`; verify each pin that has a checksum."""
    checksums = {}
    for tool in TOOLS:
        pin = pins[tool]
        require_https(pin["url"], tool)
        destination = directory / tool
        try:
            download(pin["url"], destination)
        except (OSError, http.client.HTTPException) as exc:
            raise ToolchainError(f"download failed for {tool}: {exc}") from exc
        checksums[tool] = sha256_file(destination)
        expected = pin.get("sha256")
        require(
            expected is None or checksums[tool] == expected,
            f"checksum mismatch for {tool}: expected {expected}, got {checksums[tool]}",
        )
    return checksums


def install_artifact(
    tool: str, version: str, archive: Path, prefix: Path = Path("/usr/local")
) -> None:
    binaries = prefix / "bin"
    binaries.mkdir(parents=True, exist_ok=True)
    if tool == "node":
        library = prefix / "lib" / "nodejs"
        library.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive) as bundle:
            top = bundle.next().name.split("/")[0]
            require(top.startswith(f"node-v{version}-"), f"node: unexpected archive root {top!r}")
            bundle.extractall(library, filter="data")
        for name in ("node", "npm", "npx"):
            (binaries / name).symlink_to(Path("..") / "lib" / "nodejs" / top / "bin" / name)
        return
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            members = [m for m in bundle.namelist() if m.split("/")[-1] == tool]
            require(len(members) == 1, f"{tool}: archive has no single {tool} binary")
            content = bundle.read(members[0])
    else:
        with tarfile.open(archive) as bundle:
            files = [m for m in bundle if m.isfile() and m.name.split("/")[-1] == tool]
            require(len(files) == 1, f"{tool}: archive has no single {tool} binary")
            content = bundle.extractfile(files[0]).read()
    target = binaries / tool
    target.write_bytes(content)
    target.chmod(0o755)
    if tool == "bun":
        (binaries / "bunx").symlink_to("bun")


def install_artifacts(pins: dict[str, dict], directory: Path) -> None:
    for tool in TOOLS:
        install_artifact(tool, pins[tool]["version"], directory / tool)


def added_packages(
    before: dict[str, str], after: dict[str, str], requested: list[str]
) -> dict[str, str]:
    """The resolved install set: packages added or changed, plus every requested name."""
    missing = sorted(set(requested) - set(after))
    require(not missing, f"requested packages not installed: {', '.join(missing)}")
    return {
        name: version
        for name, version in after.items()
        if before.get(name) != version or name in requested
    }


def write_text_atomically(path: str, text: str) -> None:
    target = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", delete=False
        ) as handle:
            temporary = Path(handle.name)
            handle.write(text)
        temporary.chmod(0o644)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def install(args: argparse.Namespace) -> None:
    """Run the `locked` or `resolve` build step and write the report."""
    inputs_bytes = read_bytes(args.inputs, "inputs")
    inputs = validate_inputs(parse_json(inputs_bytes, "inputs"))
    require(args.platform in PLATFORMS, f"unknown platform {args.platform!r}")
    require(
        args.snapshot in (None, inputs["debianSnapshot"]),
        "DEBIAN_SNAPSHOT differs from the inputs' debianSnapshot",
    )
    before = parse_packages(read_bytes(args.baseline, "baseline").decode("utf-8"))
    if args.mode == "locked":
        lock = parse_json(read_bytes(args.lock, "lock"), "lock")
        validate_lock(lock, inputs_bytes)
        pins = lock["platforms"][args.platform]
        artifacts = pins["artifacts"]
        bootstrapped = installed_packages().get("python3")
        require(
            bootstrapped == pins["apt"]["python3"],
            f"bootstrap python3 {bootstrapped} does not equal pin {pins['apt']['python3']}",
        )
        apt_install([f"{name}={version}" for name, version in sorted(pins["apt"].items())])
    else:
        artifacts = {
            tool: {"version": entry["version"], "url": entry["url"][args.platform]}
            for tool, entry in inputs["artifacts"].items()
        }
        apt_install(list(inputs["apt"]))
    with tempfile.TemporaryDirectory(prefix="toolchain-") as directory:
        checksums = fetch_artifacts(artifacts, Path(directory))
        install_artifacts(artifacts, Path(directory))
    report = {
        "format": FORMAT,
        "platform": args.platform,
        "inputsSha256": hashlib.sha256(inputs_bytes).hexdigest(),
        "base": inputs["base"],
        "debianSnapshot": inputs["debianSnapshot"],
        "apt": added_packages(before, installed_packages(), inputs["apt"]),
        "artifacts": {tool: {**artifacts[tool], "sha256": checksums[tool]} for tool in TOOLS},
    }
    validate_report(report)
    Path(args.report[0]).parent.mkdir(parents=True, exist_ok=True)
    write_text_atomically(args.report[0], json.dumps(report, indent=2, sort_keys=True) + "\n")


def check(args: argparse.Namespace) -> None:
    lock = validate_lock(parse_json(read_bytes(args.lock, "lock"), "lock"))
    require(args.platform in PLATFORMS, f"unknown platform {args.platform!r}")
    pins = lock["platforms"][args.platform]
    for name, version in sorted(pins["apt"].items()):
        print(f"apt {name}={version}")
    for tool in TOOLS:
        pin = pins["artifacts"][tool]
        print(f"{tool} {pin['version']} {pin['url']} sha256:{pin['sha256']}")


def flatten(value: object, prefix: str = "") -> dict[str, object]:
    if not isinstance(value, dict):
        return {prefix: value}
    flat = {}
    for key, child in value.items():
        flat.update(flatten(child, f"{prefix}.{key}" if prefix else key))
    return flat


def compare(args: argparse.Namespace) -> int:
    lock = validate_lock(parse_json(read_bytes(args.lock, "lock"), "lock"))
    report = validate_report(parse_json(read_bytes(args.report[0], "report"), "report"))
    platform = report["platform"]
    shared = ("inputsSha256", "base", "debianSnapshot")
    entry = lock["platforms"][platform]
    expected = flatten({**{key: lock[key] for key in shared}, **entry})
    actual = flatten({key: report[key] for key in (*shared, "apt", "artifacts")})
    differing = sorted(
        key for key in expected.keys() | actual.keys() if expected.get(key) != actual.get(key)
    )
    for key in differing:
        print(
            f"MISMATCH {key}: lock {expected.get(key)!r}, report {actual.get(key)!r}",
            file=sys.stderr,
        )
    if differing:
        return 1
    print(f"MATCH {platform}")
    return 0


def parse_block(path: str) -> dict:
    """Read one pasted resolution block: its header line and its canonical JSON line."""
    try:
        lines = read_bytes(path, "report").decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise ToolchainError(f"{path}: not UTF-8") from exc
    require(len(lines) == 2, f"{path}: a resolution block is exactly two lines")
    header = BLOCK_HEADER.fullmatch(lines[0])
    require(header, f"{path}: malformed resolution header")
    platform, digest = header.groups()
    require(
        hashlib.sha256(lines[1].encode("utf-8")).hexdigest() == digest,
        f"{path}: the header hash does not match the report line",
    )
    report = validate_report(parse_json(lines[1], path))
    require(report["platform"] == platform, f"{path}: header and report platforms differ")
    return report


def write_lock(args: argparse.Namespace) -> None:
    inputs_bytes = read_bytes(args.inputs, "inputs")
    inputs = validate_inputs(parse_json(inputs_bytes, "inputs"))
    expected = {
        "inputsSha256": hashlib.sha256(inputs_bytes).hexdigest(),
        "base": inputs["base"],
        "debianSnapshot": inputs["debianSnapshot"],
    }
    platforms = {}
    for path in args.report:
        report = parse_block(path)
        for key, value in expected.items():
            require(report[key] == value, f"{path}: {key} differs from the inputs file")
        platform = report["platform"]
        require(platform not in platforms, f"{path}: repeated platform {platform}")
        platforms[platform] = {"apt": report["apt"], "artifacts": report["artifacts"]}
    missing = sorted(set(PLATFORMS) - set(platforms))
    require(not missing, f"missing platform {', '.join(missing)}")
    lock = {"format": FORMAT, **expected, "platforms": platforms}
    validate_lock(lock, inputs_bytes)
    write_text_atomically(args.out, json.dumps(lock, indent=2, sort_keys=True) + "\n")


REQUIRED = {
    "locked": ("inputs", "lock", "platform", "report"),
    "resolve": ("inputs", "platform", "report"),
    "check": ("lock", "platform"),
    "compare": ("lock", "report"),
    "write-lock": ("inputs", "report", "out"),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    modes = parser.add_mutually_exclusive_group(required=True)
    for mode in REQUIRED:
        modes.add_argument(f"--{mode}", dest="mode", action="store_const", const=mode)
    parser.add_argument("--inputs", help="toolchain.inputs.json")
    parser.add_argument("--lock", help="toolchain.lock.json")
    parser.add_argument("--platform", help=" or ".join(PLATFORMS))
    parser.add_argument("--report", action="append", help="report or resolution block file")
    parser.add_argument("--out", help="lock file to write")
    parser.add_argument("--baseline", default=BASELINE, help="base image package list")
    parser.add_argument("--snapshot", help="the build's DEBIAN_SNAPSHOT")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    missing = [f"--{name}" for name in REQUIRED[args.mode] if not getattr(args, name)]
    if missing:
        parser.error(f"--{args.mode} requires {', '.join(missing)}")
    if args.mode != "write-lock" and args.report and len(args.report) > 1:
        parser.error(f"--{args.mode} takes one --report")
    try:
        if args.mode in MODES:
            install(args)
        elif args.mode == "check":
            check(args)
        elif args.mode == "compare":
            return compare(args)
        else:
            write_lock(args)
    except (
        ToolchainError,
        OSError,
        subprocess.SubprocessError,
        tarfile.TarError,
        zipfile.BadZipFile,
    ) as exc:
        print(f"install_toolchain: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
