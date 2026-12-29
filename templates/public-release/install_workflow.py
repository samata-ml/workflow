#!/usr/bin/env python3
"""Install the reviewed workflow bundle into a clone and launch sessions that use it.

Adopters copy this file to `scripts/dev/install-workflow.py`. `install` also copies it from
the verified bundle to `.workflow/bin/`, the only copy that starts reviewer sessions.
Exit 0 on success, 1 when verification or a guard refuses, and 2 on a usage or lock-format
error. It needs only the Python standard library (3.9 or later; Codex sessions need 3.11 or
later for tomllib) and Git.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import os
import platform
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPOSITORY = "samata-ml/workflow"
SIGNER = {
    "identity": (
        f"https://github.com/{REPOSITORY}/.github/workflows/publish-workflow.yml@refs/heads/main"
    ),
    "issuer": "https://token.actions.githubusercontent.com",
}
BUNDLE_ASSET = "workflow-bundle.tar.gz"
ATTESTATION_ASSET = f"{BUNDLE_ASSET}.sigstore.json"
BUNDLE_MANIFEST = "bundle-manifest.json"
INSTALLER = "templates/public-release/install_workflow.py"
SCOUT = "subagents/codebase-scout.md"
LOCK_PATH = "scripts/dev/workflow.lock.json"
LAUNCHER = ".workflow/bin/install_workflow.py"
DEFAULT_TRUSTED_REF = "refs/heads/main"
PLATFORMS = ("darwin-amd64", "darwin-arm64", "linux-amd64", "linux-arm64")
CONNECT_TIMEOUT, DOWNLOAD_TIMEOUT, COSIGN_TIMEOUT = 30, 300, 120
# A lock's image is a repository name without tag or digest; the digest is its own key.
IMAGE_REFERENCE = r"[a-z0-9.-]+(?::[0-9]+)?(?:/[a-z0-9]+(?:[._-]+[a-z0-9]+)*)+"
IMAGE_PLATFORMS = ("linux/amd64", "linux/arm64")
INDEX_TYPES = (
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
)
REGISTRY_LIMIT = 4 * 1024 * 1024
# The variables each supported client starts with, reproduced in docs/consumer-adoption.md.
# "{profile}" is the clone-local .workflow/profile/ and None keeps the inherited value. Claude
# Code keeps the real HOME, through which it finds its macOS keychain sign-in. Codex reads user
# skills from $HOME/.agents/skills, so it gets the profile as HOME. Both configuration variables
# are always set here, so the operator's own values never reach a client. The last two turn
# off claude.ai connectors and the Artifact tool in Claude Code; Codex ignores them.
CLIENT_ENVIRONMENTS = {
    client: {
        "HOME": home,
        "CLAUDE_CONFIG_DIR": "{profile}/.claude",
        "CODEX_HOME": "{profile}/.codex",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
        "CLAUDE_CODE_DISABLE_ARTIFACT": "1",
    }
    for client, home in (("claude-code", None), ("codex", "{profile}"))
}
# The directories that hold each client's sign-in and state. install never removes them.
CLIENT_DIRECTORIES = (".claude", ".codex")
# Each client's own skill directory in the profile.
SKILL_DIRECTORIES = {"claude-code": ".claude/skills", "codex": ".agents/skills"}
# The profile's Claude Code user settings: the documented opt-out from claude.ai account and
# organisation sync (honoured from the user settings file, not from a project's), and the
# documented switches for claude.ai connectors and the Artifact tool. Reproduced in
# docs/consumer-adoption.md.
PROFILE_SETTINGS = {
    "disableClaudeAiConnectors": True,
    "enableArtifact": False,
    "syncClaudeAiPlugins": False,
    "syncClaudeAiSkills": False,
}
# The profile's Codex feature switches for account apps and plugins, written to the profile's
# config.toml. "plugins" stops cached account plugins loading, which "remote_plugin" alone does
# not (round 4, E5). Reproduced in docs/consumer-adoption.md.
CODEX_FEATURES = {"apps": False, "plugins": False, "remote_plugin": False}
CODEX_CONFIG = "[features]\n" + "".join(f"{key} = false\n" for key in CODEX_FEATURES)
# Feature keys that turn those switches back on wherever they are set: "connectors" is a legacy
# alias of "apps" that wins over it (codex-cli 0.180.0).
CODEX_GUARDED_FEATURES = ("apps", "connectors", "plugins", "remote_plugin")
FEATURES_TIMEOUT = 30
BUILT_IN_NOTE = (
    "note: Claude Code built-in mods (for example easel) stay enabled; disable them in /plugin "
    "inside this profile if a review must not use them"
)
# The reviewer guard's rules, reproduced in docs/consumer-adoption.md. A path is guarded when
# any component begins with "." (G1), when its last component is one of the instruction file
# names, ignoring case (G2), or when it is the lock or the installer copy (G3).
GUARDED_PATTERNS = (
    "**/.*",
    "**/AGENTS.md",
    "**/AGENTS.override.md",
    "**/CLAUDE.md",
    "**/CLAUDE.local.md",
    "**/GEMINI.md",
    "scripts/dev/workflow.lock.json",
    "scripts/dev/install-workflow.py",
)
INSTRUCTION_NAMES = frozenset(
    pattern.removeprefix("**/").casefold()
    for pattern in GUARDED_PATTERNS
    if pattern.startswith("**/") and "*" not in pattern.removeprefix("**/")
)
GUARDED_FILES = frozenset(pattern for pattern in GUARDED_PATTERNS if "*" not in pattern)
REGULAR = ("100644", "100755")
SPECIAL = ("120000", "160000")
# Inherited variables that would point git at another repository than the current one.
GIT_LOCATION = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)
# The only inherited variables the verifier gets, so that no token or override reaches it.
VERIFIER_ENVIRONMENT = (
    "PATH",
    "TMPDIR",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
)


class Refused(Exception):
    """Verification or a guard rule failed (exit 1)."""


class Usage(Exception):
    """The arguments, the clone or the lock format are unusable (exit 2)."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Git


def run_git(root: Path, *args: str) -> subprocess.CompletedProcess:
    environment = {key: value for key, value in os.environ.items() if key not in GIT_LOCATION}
    return subprocess.run(
        ["git", "--no-replace-objects", "-C", str(root), *args],
        env=environment,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )


def git(root: Path, *args: str) -> bytes:
    result = run_git(root, *args)
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise Refused(f"git {args[0]} failed in {root}: {detail}")
    return result.stdout


def records(output: bytes) -> list[str]:
    return [os.fsdecode(part) for part in output.split(b"\0") if part]


def resolve_commit(root: Path, ref: str) -> str:
    result = run_git(
        root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"
    )
    if result.returncode:
        raise Usage(f"ref does not resolve to a commit: {ref}")
    return result.stdout.decode("ascii").strip()


def tree(root: Path, commit: str) -> dict[str, tuple[str, str]]:
    entries = {}
    for entry in records(git(root, "ls-tree", "-r", "-z", "--full-tree", commit)):
        header, path = entry.split("\t", 1)
        mode, _, oid = header.split()
        entries[path] = (mode, oid)
    return entries


class Clone:
    """The current worktree and the primary checkout that holds the shared install."""

    def __init__(self, directory: Path):
        top = run_git(directory, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if top.returncode:
            raise Usage(f"not inside a Git clone: {directory}")
        common = Path(os.fsdecode(top.stdout.rstrip(b"\n")))
        if common.name != ".git":
            raise Usage(f"unsupported clone: the Git common directory is not named .git: {common}")
        self.primary = common.parent.resolve()
        worktree = run_git(directory, "rev-parse", "--show-toplevel")
        if worktree.returncode:
            raise Usage(f"not inside a work tree: {directory}")
        self.worktree = Path(os.fsdecode(worktree.stdout.rstrip(b"\n"))).resolve()
        self.workflow = self.primary / ".workflow"
        self.profile = self.workflow / "profile"
        self.launcher = self.primary / LAUNCHER

    def check_workflow_directory(self, trusted: str) -> None:
        """Refuse tracked `.workflow/` content, then a `.workflow/` that is not ignored."""
        listings = [
            (f"tracked in {root}", records(git(root, "ls-files", "-z")))
            for root in dict.fromkeys((self.worktree, self.primary))
        ]
        listings.append(("tracked by the trusted ref", list(tree(self.worktree, trusted))))
        # Ignoring case: on a case-insensitive file system another spelling is the same directory.
        offending = [
            f"  {path} ({where})"
            for where, paths in listings
            for path in paths
            if path.split("/")[0].casefold() == ".workflow"
        ]
        if offending:
            raise Refused(".workflow/ must hold no tracked content:\n" + "\n".join(offending))
        if run_git(self.primary, "check-ignore", "-q", ".workflow/").returncode:
            raise Refused(f".workflow/ is not ignored in {self.primary}; add it to .gitignore")

    def confine(self, path: Path) -> Path:
        """Return `path` once it is known to stay inside `.workflow/` through every link."""
        root = self.primary / ".workflow"
        if root.is_symlink() or not path.parent.resolve().is_relative_to(root):
            raise Refused(f"path leaves .workflow/ through a link: {path}")
        return path


# Lock


def fields(value: object, name: str, required: set[str], optional: set[str] = frozenset()) -> dict:
    if not isinstance(value, dict):
        raise Usage(f"lock: {name} must be an object")
    missing = sorted(required - value.keys())
    unknown = sorted(value.keys() - required - optional)
    if missing or unknown:
        raise Usage(f"lock: {name} has missing keys {missing} and unknown keys {unknown}")
    return value


def matching(value: object, name: str, pattern: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise Usage(f"lock: {name} is malformed: {value!r}")
    return value


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise Usage(f"lock: duplicate key {key!r}")
        value[key] = item
    return value


def parse_lock(data: bytes) -> dict:
    """Return the validated lock. The check is syntax only and needs no network."""
    try:
        lock = json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)
    except ValueError as error:
        raise Usage(f"lock: not UTF-8 JSON: {error}") from error
    required = {"version", "repository", "commit", "bundle", "signer", "verifier", "skills"}
    fields(lock, "the lock", required, {"image"})
    if type(lock["version"]) is not int or lock["version"] != 1:
        raise Usage("lock: version must be 1")
    if lock["repository"] != REPOSITORY:
        raise Usage(f"lock: repository must be {REPOSITORY}")
    commit = matching(lock["commit"], "commit", r"[0-9a-f]{40}")
    bundle = fields(lock["bundle"], "bundle", {"url", "sha256", "attestationUrl"})
    matching(bundle["sha256"], "bundle.sha256", r"[0-9a-f]{64}")
    base = f"https://github.com/{REPOSITORY}/releases/download/workflow-bundle-{commit[:12]}/"
    for key, asset in (("url", BUNDLE_ASSET), ("attestationUrl", ATTESTATION_ASSET)):
        if bundle[key] != base + asset:
            raise Usage(f"lock: bundle.{key} must be {base + asset}")
    if fields(lock["signer"], "signer", set(SIGNER)) != SIGNER:
        raise Usage(f"lock: signer must be {SIGNER}")
    verifier = fields(lock["verifier"], "verifier", {"tool", "version", "platforms"})
    if verifier["tool"] != "cosign":
        raise Usage("lock: verifier.tool must be cosign")
    matching(verifier["version"], "verifier.version", r"v?[0-9]+\.[0-9]+\.[0-9]+")
    platforms = fields(verifier["platforms"], "verifier.platforms", set(PLATFORMS))
    for key, entry in platforms.items():
        fields(entry, key, {"url", "sha256"})
        matching(entry["url"], f"{key}.url", r"https://\S+")
        matching(entry["sha256"], f"{key}.sha256", r"[0-9a-f]{64}")
    skills = lock["skills"]
    if not isinstance(skills, list) or not skills:
        raise Usage("lock: skills must be a non-empty list")
    for name in skills:
        matching(name, "skills", r"[a-z0-9][a-z0-9-]*")
    if skills != sorted(set(skills)):
        raise Usage("lock: skills must be sorted and free of duplicates")
    if "image" in lock:
        image = fields(lock["image"], "image", {"reference", "digest"})
        matching(image["reference"], "image.reference", IMAGE_REFERENCE)
        matching(image["digest"], "image.digest", r"sha256:[0-9a-f]{64}")
    return lock


def read_lock(clone: Clone, path: Path | None) -> tuple[dict, str]:
    path = path or clone.worktree / LOCK_PATH
    try:
        data = path.read_bytes()
    except OSError as error:
        raise Usage(f"cannot read the lock {path}: {error.strerror}") from error
    return parse_lock(data), sha256(data)


# Download and verification


def download(url: str, destination: Path) -> None:
    """Fetch `url` anonymously with the connect and total timeouts."""
    deadline = time.monotonic() + DOWNLOAD_TIMEOUT
    with urllib.request.urlopen(url, timeout=CONNECT_TIMEOUT) as response:
        with destination.open("wb") as stream:
            while chunk := response.read1(1 << 16):
                stream.write(chunk)
                if time.monotonic() > deadline:
                    raise Refused(f"download took over {DOWNLOAD_TIMEOUT} s: {url}")


def verify_attestation(
    cosign: Path, bundle: Path, attestation: Path, signer: dict, environment: dict
) -> None:
    command = [str(cosign), "verify-blob-attestation", "--bundle", str(attestation)]
    command += ["--certificate-identity", signer["identity"]]
    command += ["--certificate-oidc-issuer", signer["issuer"]]
    command += ["--type", "slsaprovenance1", str(bundle)]
    try:
        result = subprocess.run(
            command,
            env=environment,
            cwd=bundle.parent,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=COSIGN_TIMEOUT,
        )
    except subprocess.TimeoutExpired as error:
        raise Refused(f"cosign took over {COSIGN_TIMEOUT} s") from error
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise Refused(f"attestation verification failed: {detail}")


def verify_signature(cosign: Path, image: str, signer: dict, environment: dict) -> None:
    command = [str(cosign), "verify"]
    command += ["--certificate-identity", signer["identity"]]
    command += ["--certificate-oidc-issuer", signer["issuer"], image]
    try:
        result = subprocess.run(
            command,
            env=environment,
            cwd=environment["HOME"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=COSIGN_TIMEOUT,
        )
    except subprocess.TimeoutExpired as error:
        raise Refused(f"cosign took over {COSIGN_TIMEOUT} s") from error
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise Refused(f"image signature verification failed: {detail}")


def registry_read(request: urllib.request.Request) -> bytes:
    with urllib.request.urlopen(request, timeout=CONNECT_TIMEOUT) as response:
        data = response.read(REGISTRY_LIMIT + 1)
    if len(data) > REGISTRY_LIMIT:
        raise Refused(f"registry response is over {REGISTRY_LIMIT} bytes: {request.full_url}")
    return data


def registry_token(challenge: str, repository: str) -> str:
    """Return the anonymous pull token that the registry's Bearer challenge offers."""
    values = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
    realm = values.get("realm", "")
    if not challenge.startswith("Bearer ") or not realm.startswith("https://"):
        raise Refused(f"the registry offers no anonymous HTTPS token: {challenge!r}")
    query = {"scope": values.get("scope", f"repository:{repository}:pull")}
    if "service" in values:
        query["service"] = values["service"]
    request = urllib.request.Request(f"{realm}?{urllib.parse.urlencode(query)}")
    try:
        answer = json.loads(registry_read(request))
        token = answer.get("token") or answer["access_token"]
    except (ValueError, KeyError, AttributeError) as error:
        raise Refused(f"unreadable registry token from {realm}") from error
    return str(token)


def image_manifest(reference: str, digest: str) -> bytes:
    """Fetch the manifest `digest` of the image repository `reference` anonymously."""
    host, repository = reference.split("/", 1)
    url = f"https://{host}/v2/{repository}/manifests/{digest}"
    request = urllib.request.Request(url, headers={"Accept": ", ".join(INDEX_TYPES)})
    try:
        return registry_read(request)
    except urllib.error.HTTPError as error:
        if error.code != 401:
            raise Refused(f"the registry answered {error.code} for {url}") from error
        challenge = error.headers.get("WWW-Authenticate", "")
    # Unredirected, so the token never follows a redirect to another host.
    token = registry_token(challenge, repository)
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    return registry_read(request)


def platform_key() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()
    machine = {"x86_64": "amd64", "aarch64": "arm64"}.get(machine, machine)
    key = f"{system}-{machine}"
    if key not in PLATFORMS:
        raise Refused(f"no pinned cosign for this platform: {key}")
    return key


def pinned_cosign(clone: Clone, verifier: dict, fetch) -> Path:
    """Return the pinned cosign in `.workflow/tools/`, downloading it when absent or stale."""
    key = platform_key()
    pin = verifier["platforms"][key]
    tool = clone.confine(clone.workflow / "tools" / f"cosign-{verifier['version']}-{key}")
    if not tool.is_symlink() and tool.is_file() and sha256(tool.read_bytes()) == pin["sha256"]:
        return tool
    with tempfile.TemporaryDirectory(dir=tool.parent) as temporary:
        candidate = Path(temporary) / "cosign"
        fetch(pin["url"], candidate)
        if sha256(candidate.read_bytes()) != pin["sha256"]:
            raise Refused(f"cosign checksum mismatch: {pin['url']}")
        candidate.chmod(0o755)
        os.replace(candidate, tool)
    return tool


def safe_name(name: str) -> bool:
    return (
        name not in ("", ".")
        and not name.startswith("/")
        and "\\" not in name
        and posixpath.normpath(name) == name
        and ".." not in name.split("/")
    )


def read_bundle(data: bytes, commit: str) -> dict[str, tuple[int, bytes]]:
    """Return every file of the bundle with its mode, checked against the bundle manifest."""
    files: dict[str, tuple[int, bytes]] = {}
    directories = set()
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            for member in archive:
                name = member.name
                if not safe_name(name):
                    raise Refused(f"unsafe bundle entry: {name!r}")
                if name in files or name in directories:
                    raise Refused(f"duplicate bundle entry: {name!r}")
                if member.isdir():
                    directories.add(name)
                elif member.isreg():
                    files[name] = (member.mode, archive.extractfile(member).read())
                else:
                    raise Refused(f"bundle entry is not a file or directory: {name!r}")
        listed = json.loads(files[BUNDLE_MANIFEST][1])
        if (listed["version"], listed["repository"]) != (1, REPOSITORY):
            raise Refused("unsupported bundle manifest")
        if listed["commit"] != commit:
            raise Refused(f"bundle is of commit {listed['commit']}, not the locked {commit}")
        expected = {entry["path"]: (entry["mode"], entry["sha256"]) for entry in listed["files"]}
        if len(expected) != len(listed["files"]):
            raise Refused("bundle manifest lists a path twice")
    except (tarfile.TarError, OSError, EOFError, KeyError, TypeError, ValueError) as error:
        raise Refused(f"unreadable bundle: {error!r}") from error
    unlisted = sorted(files.keys() - expected.keys() - {BUNDLE_MANIFEST})
    missing = sorted(expected.keys() - files.keys())
    if unlisted or missing:
        raise Refused(f"bundle differs from its manifest: unlisted {unlisted}, missing {missing}")
    parents = set()
    for name in files:
        parts = name.split("/")
        parents.update("/".join(parts[:depth]) for depth in range(1, len(parts)))
    if directories - parents or parents & files.keys():
        raise Refused(f"bundle has unlisted directories: {sorted(directories - parents)}")
    for name, (mode, digest) in expected.items():
        actual_mode, content = files[name]
        if (
            f"{actual_mode:04o}" != mode
            or mode not in ("0644", "0755")
            or sha256(content) != digest
        ):
            raise Refused(f"bundle entry differs from its manifest digest or mode: {name!r}")
    return files


def verifier_environment(clone: Clone) -> dict[str, str]:
    """Return cosign's environment, with its HOME and TUF cache inside `.workflow/tools/`."""
    tools = clone.confine(clone.workflow / "tools")
    tools.mkdir(parents=True, exist_ok=True)
    home = clone.confine(tools / "home")
    cache = clone.confine(tools / "sigstore")
    home.mkdir(exist_ok=True)
    cache.mkdir(exist_ok=True)
    environment = {key: os.environ[key] for key in VERIFIER_ENVIRONMENT if key in os.environ}
    return environment | {"HOME": str(home), "TUF_ROOT": str(cache)}


def fetch_bundle(clone: Clone, lock: dict, fetch, verifier) -> dict[str, tuple[int, bytes]]:
    """Download and verify the locked bundle: digest, attestation, then contents."""
    environment = verifier_environment(clone)
    tools = clone.workflow / "tools"
    with tempfile.TemporaryDirectory(dir=tools) as temporary:
        bundle = Path(temporary) / BUNDLE_ASSET
        attestation = Path(temporary) / ATTESTATION_ASSET
        fetch(lock["bundle"]["url"], bundle)
        data = bundle.read_bytes()
        if sha256(data) != lock["bundle"]["sha256"]:
            raise Refused("bundle checksum does not match the lock")
        fetch(lock["bundle"]["attestationUrl"], attestation)
        cosign = pinned_cosign(clone, lock["verifier"], fetch)
        verifier(cosign, bundle, attestation, lock["signer"], environment)
    files = read_bundle(data, lock["commit"])
    required = [f"global-skills/{name}/SKILL.md" for name in lock["skills"]]
    missing = [name for name in [*required, SCOUT, INSTALLER] if name not in files]
    if missing:
        raise Refused(f"the verified bundle lacks: {missing}")
    return files


def check_image(clone: Clone, lock: dict, fetch, registry, image_verifier) -> None:
    """Verify the locked image index: its digest, both platforms, then its signature."""
    reference, digest = lock["image"]["reference"], lock["image"]["digest"]
    data = registry(reference, digest)
    if f"sha256:{sha256(data)}" != digest:
        raise Refused(f"the image index of {reference} does not have the locked digest {digest}")
    try:
        index = json.loads(data)
        if index["mediaType"] not in INDEX_TYPES:
            raise Refused(f"the locked image digest is not an image index: {index['mediaType']}")
        found = {
            f"{entry['platform']['os']}/{entry['platform']['architecture']}"
            for entry in index["manifests"]
        }
    except (ValueError, KeyError, TypeError) as error:
        raise Refused(f"unreadable image index: {error!r}") from error
    missing = sorted(set(IMAGE_PLATFORMS) - found)
    if missing:
        raise Refused(f"the image index lacks: {missing}")
    environment = verifier_environment(clone)
    cosign = pinned_cosign(clone, lock["verifier"], fetch)
    image_verifier(cosign, f"{reference}@{digest}", lock["signer"], environment)


# Install


def read_state(clone: Clone) -> dict:
    try:
        state = json.loads((clone.workflow / "state.json").read_bytes())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def write_atomically(path: Path, content: bytes, mode: int) -> None:
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".new-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def profile_links(clone: Clone, lock: dict) -> dict[Path, Path]:
    """Return every managed link of the profile with its absolute target."""
    installed = clone.workflow / "bundle" / lock["commit"]
    profile = clone.profile
    links = {
        profile / directory / name: installed / "global-skills" / name
        for directory in SKILL_DIRECTORIES.values()
        for name in lock["skills"]
    }
    links[profile / ".gemini" / "config" / "skills"] = profile / SKILL_DIRECTORIES["codex"]
    links[profile / ".claude" / "agents" / "codebase-scout.md"] = installed / SCOUT
    return links


def replace_link(name: Path, target: Path) -> None:
    if name.is_symlink() and name.readlink() == target:
        return
    temporary = name.parent / f".new-{name.name}"
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, name)


def install(clone: Clone, lock: dict, digest: str, files: dict) -> None:
    directories = [clone.confine(clone.profile / name) for name in CLIENT_DIRECTORIES]
    invalid = [
        str(path)
        for path in directories
        if path.is_symlink() or (path.exists() and not path.is_dir())
    ]
    if invalid:
        raise Refused(f"profile paths exist and are not real directories: {invalid}")
    skills = [clone.profile / name for name in SKILL_DIRECTORIES.values()]
    own, shared = skills
    # Earlier installs linked Claude Code's skill directory to the shared one.
    earlier = own.is_symlink() and own.readlink() == shared
    if not earlier and (own.is_symlink() or (own.exists() and not own.is_dir())):
        raise Refused(f"profile paths exist and are not real directories: {[str(own)]}")
    links = profile_links(clone, lock)
    settings = clone.profile / ".claude" / "settings.json"
    codex_config = clone.profile / ".codex" / "config.toml"
    for name in [*links, shared / "any", settings, codex_config]:
        clone.confine(name)
    conflicts = [str(name) for name in links if name.exists() and not name.is_symlink()]
    if conflicts:
        raise Refused(f"profile paths exist and are not links: {conflicts}")

    bundles = clone.confine(clone.workflow / "bundle")
    bundles.mkdir(parents=True, exist_ok=True)
    staging = clone.confine(bundles / f"{lock['commit']}.staging")
    retired = clone.confine(bundles / f"{lock['commit']}.retired")
    for leftover in (staging, retired):
        if leftover.exists():
            shutil.rmtree(leftover)
    for name, (mode, content) in files.items():
        output = staging / name
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as stream:
            stream.write(content)
        output.chmod(mode)
    destination = clone.confine(bundles / lock["commit"])
    previous = read_state(clone).get("commit")
    if destination.exists():
        os.rename(destination, retired)
    os.rename(staging, destination)
    if retired.exists():
        shutil.rmtree(retired)

    if earlier:
        own.unlink()
    for directory in [*directories, *skills]:
        directory.mkdir(parents=True, exist_ok=True)
    for name, target in links.items():
        name.parent.mkdir(parents=True, exist_ok=True)
        replace_link(name, target)
    for name in [entry for directory in skills for entry in directory.iterdir()]:
        # A managed link points into the install. install deletes nothing else there, and
        # session refuses until whatever else there is has been removed.
        if name not in links and name.is_symlink() and name.readlink().is_relative_to(bundles):
            name.unlink()
    # Each client writes its own state into these files, so an existing one is never rewritten.
    if not os.path.lexists(settings):
        write_atomically(settings, (json.dumps(PROFILE_SETTINGS) + "\n").encode("utf-8"), 0o644)
    if not os.path.lexists(codex_config):
        write_atomically(codex_config, CODEX_CONFIG.encode("utf-8"), 0o644)

    launcher = clone.confine(clone.launcher)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    content = (destination / INSTALLER).read_bytes()
    write_atomically(launcher, content, 0o755)
    state = {
        "version": 1,
        "commit": lock["commit"],
        "lockSha256": digest,
        "launcherSha256": sha256(content),
    }
    write_atomically(
        clone.confine(clone.workflow / "state.json"),
        (json.dumps(state, indent=2) + "\n").encode("utf-8"),
        0o644,
    )

    # Keep the previous bundle for a quick rollback; a repeat install prunes nothing.
    if previous != lock["commit"]:
        for directory in bundles.iterdir():
            if directory.name not in (lock["commit"], previous) and not directory.is_symlink():
                shutil.rmtree(directory)


def check_state(clone: Clone, lock: dict, digest: str, advice: str) -> None:
    state = read_state(clone)
    differences = [
        f"{key}: installed {state.get(key)!r}, locked {value!r}"
        for key, value in (("commit", lock["commit"]), ("lockSha256", digest))
        if state.get(key) != value
    ]
    if differences:
        raise Refused(f"the install does not match the lock ({'; '.join(differences)}); {advice}")


# Skill directory check


def check_skill_directory(clone: Clone, client: str, lock: dict, command=None) -> None:
    """Refuse when the client would load skills, plugins or account tools install did not allow.

    `command` is the client command; for Codex its first word answers `features list`.
    """
    directory = clone.profile / SKILL_DIRECTORIES[client]
    installed = clone.workflow / "bundle" / lock["commit"] / "global-skills"
    managed = {name: installed / name for name in lock["skills"]}
    found = []
    if directory.is_symlink() or not directory.is_dir():
        found.append((directory, "is not a real directory; move it away and run install"))
    else:
        found += [
            (entry, "is not a link that install manages; remove it")
            for entry in sorted(directory.iterdir())
            if not (entry.is_symlink() and entry.readlink() == managed.get(entry.name))
        ]
    if client == "claude-code":
        plugins = clone.profile / ".claude" / "plugins" / "synced"
        if os.path.lexists(plugins):
            found.append((plugins, "holds plugins synced from claude.ai; remove it"))
        settings = clone.profile / ".claude" / "settings.json"
        try:
            value = json.loads(settings.read_bytes())
        except (OSError, ValueError):
            value = None
        if not isinstance(value, dict) or any(
            key not in value or value[key] is not expected
            for key, expected in PROFILE_SETTINGS.items()
        ):
            keys = json.dumps(PROFILE_SETTINGS)[1:-1]
            advice = f"add {keys} to its JSON object, or remove the file and run install"
            found.append((settings, f"does not turn claude.ai account features off; {advice}"))
    else:
        found += codex_profile_findings(clone)
        found += codex_project_findings(clone.worktree, Path.cwd())
        if command and not found:
            found += codex_effective_findings(command[0], client_environment(client, clone.profile))
    if found:
        listing = "\n".join(f"  {path} {reason}" for path, reason in found)
        raise Refused(f"the {client} profile is not as installed:\n{listing}")


def toml_features(path: Path) -> tuple[dict | None, str | None]:
    """Return (the `features` table or {}, None), or (None, why it cannot be read)."""
    try:
        import tomllib
    except ImportError:
        return None, "cannot be read: Codex sessions need Python 3.11 or later"
    try:
        value = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return None, f"is not valid TOML ({error})"
    features = value.get("features", {})
    if not isinstance(features, dict):
        return None, "has a features value that is not a table"
    return features, None


def codex_profile_findings(clone: Clone) -> list[tuple[Path, str]]:
    found = []
    config = clone.profile / ".codex" / "config.toml"
    lines = CODEX_CONFIG.strip().replace("\n", "; ")
    if not config.is_file():
        found.append((config, f"is missing; run install, or create it holding {lines}"))
    else:
        features, problem = toml_features(config)
        if problem:
            found.append((config, problem))
        elif any(features.get(key) is not False for key in CODEX_FEATURES) or (
            features.get("connectors", False) is not False
        ):
            found.append(
                (
                    config,
                    f"does not turn Codex account apps and plugins off; it needs {lines}"
                    " and no connectors other than false",
                )
            )
    cache = clone.profile / ".codex" / "plugins" / "cache"
    if cache.is_dir():
        found += [
            (entry, "is a cached account or catalog plugin; remove it")
            for entry in sorted(cache.iterdir())
        ]
    return found


def codex_project_findings(top: Path, current: Path) -> list[tuple[Path, str]]:
    """Project `.codex/config.toml` files from `top` down to `current` that turn a switch on."""
    top, current = top.resolve(), current.resolve()
    if not current.is_relative_to(top):
        current = top
    directories = [
        top,
        *(
            top / Path(*current.relative_to(top).parts[:n])
            for n in range(1, len(current.relative_to(top).parts) + 1)
        ),
    ]
    found = []
    for directory in directories:
        config = directory / ".codex" / "config.toml"
        if not config.is_file():
            continue
        features, problem = toml_features(config)
        if problem:
            found.append((config, problem))
            continue
        on = [key for key in CODEX_GUARDED_FEATURES if features.get(key, False) is not False]
        if on:
            found.append(
                (
                    config,
                    f"sets features {', '.join(on)} to something other than false,"
                    " which overrides the profile",
                )
            )
    return found


def codex_effective_findings(binary: str, environment: dict) -> list[tuple[Path, str]]:
    """Ask Codex which CODEX_FEATURES values it resolves from every layer it reads."""
    command = [binary, "features", "list"]
    shown = " ".join(command)
    try:
        result = subprocess.run(
            command, env=environment, capture_output=True, text=True, timeout=FEATURES_TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return [(Path(binary), f"could not report its features ({shown}: {error})")]
    if result.returncode:
        return [
            (Path(binary), f"could not report its features ({shown} exited {result.returncode})")
        ]
    values = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 2:
            values[fields[0]] = fields[-1]
    wrong = [
        f"{key}={values.get(key, 'missing')}"
        for key in CODEX_FEATURES
        if values.get(key) != "false"
    ]
    if wrong:
        return [
            (
                Path(binary),
                f"resolves {', '.join(wrong)} ({shown}); every layer must keep them false",
            )
        ]
    return []


# Reviewer guard


def is_guarded(path: str) -> bool:
    parts = path.rstrip("/").split("/")
    return (
        any(part.startswith(".") for part in parts)
        or parts[-1].casefold() in INSTRUCTION_NAMES
        or path in GUARDED_FILES
    )


def uncommitted(root: Path) -> list[tuple[str, str]]:
    """R1: the guarded, symlink and submodule changes that are not committed."""
    output = git(
        root,
        "status",
        "--porcelain=v2",
        "-z",
        "--untracked-files=all",
        "--ignore-submodules=none",
        "--no-renames",
    )
    found = []
    for entry in records(output):
        kind = entry[0]
        if kind == "?":
            path = entry[2:]
            if is_guarded(path) or os.path.islink(root / path):
                found.append((path, "R1: untracked guarded path or symlink"))
            continue
        # "1" has three modes (HEAD, index, work tree); the unmerged "u" has four.
        parts = entry.split(" ", 8 if kind == "1" else 10)
        submodule, path = parts[2], parts[-1]
        modes = parts[3:6] if kind == "1" else parts[3:7]
        if is_guarded(path) or submodule != "N..." or any(mode in SPECIAL for mode in modes):
            found.append((path, "R1: uncommitted guarded, symlink or submodule change"))
    return found


def committed(root: Path, trusted: str, reviewed: str) -> list[tuple[str, str]]:
    """R2: the guarded, symlink and submodule changes between two commits' trees."""
    output = git(
        root,
        "diff-tree",
        "-r",
        "-z",
        "--no-renames",
        "--raw",
        "--ignore-submodules=none",
        trusted,
        reviewed,
    )
    parts = records(output)
    if len(parts) % 2:
        raise Refused("git diff-tree printed an unpaired record")
    found = []
    for header, path in zip(parts[::2], parts[1::2]):
        old, new = header.lstrip(":").split()[:2]
        if is_guarded(path) or old in SPECIAL or new in SPECIAL:
            found.append(
                (path, f"R2: commit {reviewed[:12]} changes a guarded path, symlink or submodule")
            )
    return found


def stray_links(root: Path, trusted: str) -> list[tuple[str, str]]:
    """R3: guarded links of the trusted tree that lead outside the guarded files."""
    entries = tree(root, trusted)
    found = []
    for path, (mode, oid) in entries.items():
        if mode != "120000" or not is_guarded(path):
            continue
        text = os.fsdecode(git(root, "cat-file", "blob", oid))
        target = posixpath.normpath(posixpath.join(posixpath.dirname(path), text))
        if (
            text.startswith("/")
            or target == ".."
            or target.startswith("../")
            or not is_guarded(target)
            or entries.get(target, ("",))[0] not in REGULAR
        ):
            found.append((path, f"R3: guarded link to {text!r}, not a guarded file"))
    return found


def guard(clone: Clone, trusted: str, reviewed: str) -> None:
    head = resolve_commit(clone.worktree, "HEAD")
    found = uncommitted(clone.worktree)
    for commit in dict.fromkeys((head, reviewed)):
        found += committed(clone.worktree, trusted, commit)
    found += stray_links(clone.worktree, trusted)
    # R4: a client also loads instruction files above a linked worktree inside the primary.
    if clone.worktree != clone.primary and clone.worktree.is_relative_to(clone.primary):
        above = uncommitted(clone.primary)
        above += committed(clone.primary, trusted, resolve_commit(clone.primary, "HEAD"))
        found += [(str(clone.primary / path), f"R4, {rule}") for path, rule in above]
    if found:
        listing = "\n".join(f"  {path} ({rule})" for path, rule in dict.fromkeys(found))
        raise Refused(f"reviewer session refused:\n{listing}")


def check_launcher(clone: Clone, script: Path, trusted: str) -> dict:
    """Return the trusted lock, if the running script is the installed launcher matching it."""
    command = (
        f"python3 {clone.launcher} session --role reviewer --client <client> "
        "--reviewed-ref <branch> -- <client command>"
    )
    if os.path.realpath(script) != str(clone.launcher):
        raise Refused(f"reviewer sessions start only through the trusted launcher:\n  {command}")
    advice = "run install from a checkout of the trusted ref"
    state = read_state(clone)
    commit = state.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise Refused(f"nothing is installed; {advice}")
    try:
        manifest = json.loads((clone.workflow / "bundle" / commit / BUNDLE_MANIFEST).read_bytes())
        listed = {entry["path"]: entry["sha256"] for entry in manifest["files"]}
        digest = sha256(clone.launcher.read_bytes())
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused(f"the install is unreadable ({error}); {advice}") from error
    if not digest == state.get("launcherSha256") == listed.get(INSTALLER):
        raise Refused(f"the launcher {clone.launcher} differs from the installed one; {advice}")
    blob = run_git(clone.worktree, "cat-file", "blob", f"{trusted}:{LOCK_PATH}")
    if blob.returncode:
        raise Refused(f"the trusted ref does not track {LOCK_PATH}")
    try:
        lock = parse_lock(blob.stdout)
    except Usage as error:
        raise Refused(f"the trusted ref's lock is invalid: {error}") from error
    check_state(clone, lock, sha256(blob.stdout), advice)
    return lock


# Command line


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=__doc__)
    commands = top.add_subparsers(dest="command", required=True)
    for name in ("install", "verify", "session"):
        command = commands.add_parser(name)
        command.add_argument("--trusted-ref", default=DEFAULT_TRUSTED_REF)
        if name == "session":
            command.add_argument("--role", required=True, choices=("author", "reviewer"))
            command.add_argument("--client", required=True, choices=tuple(CLIENT_ENVIRONMENTS))
            command.add_argument("--reviewed-ref")
        else:
            command.add_argument("--lock", type=Path, help=f"default: {LOCK_PATH}")
    return top


def client_environment(client: str, profile: Path) -> dict[str, str]:
    """Return the caller's environment with the client's variables of CLIENT_ENVIRONMENTS."""
    environment = dict(os.environ)
    for key, value in CLIENT_ENVIRONMENTS[client].items():
        if value is not None:
            environment[key] = value.format(profile=profile)
    return environment


def start_session(clone: Clone, args, client: list[str], trusted: str, script: Path) -> None:
    if args.role == "author":
        clone.check_workflow_directory(trusted)
        lock, digest = read_lock(clone, None)
        check_state(clone, lock, digest, "run install")
    else:
        reviewed = resolve_commit(clone.worktree, args.reviewed_ref)
        clone.check_workflow_directory(trusted)
        lock = check_launcher(clone, script, trusted)
        guard(clone, trusted, reviewed)
    check_skill_directory(clone, args.client, lock, client)
    if args.role == "reviewer" and args.client == "claude-code":
        print(BUILT_IN_NOTE, file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execvpe(client[0], client, client_environment(args.client, clone.profile))


def main(
    argv=None,
    *,
    fetch=download,
    verifier=verify_attestation,
    registry=image_manifest,
    image_verifier=verify_signature,
    script=__file__,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    client = []
    if "--" in argv:
        split = argv.index("--")
        argv, client = argv[:split], argv[split + 1 :]
    top = parser()
    args = top.parse_args(argv)
    if args.command == "session":
        if (args.role == "reviewer") != (args.reviewed_ref is not None):
            top.error("--reviewed-ref is required with --role reviewer and only with it")
        if not client:
            top.error("session needs a client command after --")
    elif client:
        top.error(f"{args.command} takes no client command")
    try:
        clone = Clone(Path.cwd())
        trusted = resolve_commit(clone.worktree, args.trusted_ref)
        if args.command == "session":
            start_session(clone, args, client, trusted, Path(script))
        clone.check_workflow_directory(trusted)
        lock, digest = read_lock(clone, args.lock)
        files = fetch_bundle(clone, lock, fetch, verifier)
        if args.command == "install":
            install(clone, lock, digest, files)
            print(f"installed {lock['commit']} into {clone.workflow}", file=sys.stderr)
        elif "image" in lock:
            check_image(clone, lock, fetch, registry, image_verifier)
    except Usage as error:
        print(f"usage error: {error}", file=sys.stderr)
        return 2
    except (Refused, OSError, http.client.HTTPException) as error:
        print(f"refused: {error}", file=sys.stderr)
        if args.command == "verify":
            print(json.dumps({"ok": False, "error": str(error)}))
        return 1
    if args.command == "verify":
        result = {"ok": True, "commit": lock["commit"], "skills": lock["skills"]}
        if "image" in lock:
            result["image"] = lock["image"]
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
