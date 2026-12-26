#!/usr/bin/env python3
"""Registry, sibling-spoke and governance fixture run by the devcontainer-adoption job.

    adoption.py publish --work DIR --amd64 TARBALL --arm64 TARBALL
    adoption.py spoke|child|missing-digest|floating|revert|governance --work DIR

Needs Docker with Buildx, npx and a disposable registry on 127.0.0.1:5000 (stopped before
`governance`). Each step exits non-zero on the first failed expectation.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent
STARTERS = FIXTURES.parent
CHECKER = STARTERS / "check_starter.py"
REGISTRY = "127.0.0.1:5000"
BASE_REPOSITORY = "workflow-base"
CHILD_REPOSITORY = "spoke-child"
OVERLAY = "/usr/local/share/repository-overlay"
PLATFORMS = ("amd64", "arm64")
MANIFEST_TYPES = (
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
)
INDEX_TYPE = "application/vnd.oci.image.index.v1+json"
CLI = ("npx", "--yes", "@devcontainers/cli@0.89.0")
IDENTITY = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid")


class Failed(Exception):
    pass


def run(*argv: str, cwd: Path | None = None, expect: int | None = 0, timeout: int = 1800) -> str:
    """Run a command, echo its output and return stdout. expect=None accepts any failure."""
    print("$", " ".join(argv), flush=True)
    result = subprocess.run(
        argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False
    )
    sys.stdout.write(result.stdout)
    sys.stdout.write(result.stderr)
    sys.stdout.flush()
    failed = result.returncode == 0 if expect is None else result.returncode != expect
    if failed:
        raise Failed(f"unexpected exit {result.returncode}: {' '.join(argv)}")
    return result.stdout


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise Failed(message)


def oci_index(manifests: dict[str, tuple[str, str, int]]) -> bytes:
    """The index bytes for {architecture: (media type, digest, size)}."""
    index = {
        "schemaVersion": 2,
        "mediaType": INDEX_TYPE,
        "manifests": [
            {
                "mediaType": media_type,
                "digest": digest,
                "size": size,
                "platform": {"architecture": architecture, "os": "linux"},
            }
            for architecture, (media_type, digest, size) in sorted(manifests.items())
        ],
    }
    return json.dumps(index, sort_keys=True, separators=(",", ":")).encode()


def registry_call(path: str, data: bytes | None = None, content_type: str = ""):
    headers = {"Accept": ", ".join(MANIFEST_TYPES)}
    if content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(
        f"http://{REGISTRY}/v2/{path}",
        data=data,
        headers=headers,
        method="GET" if data is None else "PUT",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.headers, response.read()


def publish_image(local: str, repository: str, tag: str) -> tuple[str, str, int]:
    """Push a local image and return its manifest's media type, digest and size."""
    target = f"{REGISTRY}/{repository}:{tag}"
    run("docker", "tag", local, target)
    run("docker", "push", "--quiet", target)
    run("docker", "image", "rm", target, local)
    headers, body = registry_call(f"{repository}/manifests/{tag}")
    return headers["Content-Type"], "sha256:" + hashlib.sha256(body).hexdigest(), len(body)


def load_state(work: Path) -> dict:
    return json.loads((work / "state.json").read_text(encoding="utf-8"))


def save_state(work: Path, state: dict) -> None:
    (work / "state.json").write_text(json.dumps(state, indent="\t") + "\n", encoding="utf-8")


def publish(work: Path, tarballs: dict[str, str]) -> None:
    manifests = {}
    for architecture in PLATFORMS:
        run("docker", "load", "--input", tarballs[architecture])
        loaded = run(
            "docker", "image", "inspect", "--format", "{{.Architecture}}", "workflow-fixture-base"
        ).strip()
        expect(loaded == architecture, f"loaded {loaded}, expected {architecture}")
        manifests[architecture] = publish_image(
            "workflow-fixture-base", BASE_REPOSITORY, architecture
        )
    body = oci_index(manifests)
    registry_call(f"{BASE_REPOSITORY}/manifests/reviewed", body, INDEX_TYPE)
    reference = f"{REGISTRY}/{BASE_REPOSITORY}@sha256:{hashlib.sha256(body).hexdigest()}"
    inspected = run("docker", "buildx", "imagetools", "inspect", reference)
    for architecture in PLATFORMS:
        expect(f"linux/{architecture}" in inspected, f"the index lacks linux/{architecture}")
    expect(INDEX_TYPE in inspected, "the published reference is not an OCI index")
    save_state(work, {"base": reference})


def commit_all(repository: Path, message: str) -> None:
    run("git", "add", "--", ".", cwd=repository)
    run("git", *IDENTITY, "-c", "commit.gpgsign=false", "commit", "-qm", message, cwd=repository)


def adopter(work: Path, name: str, image: str, *, dockerfile: bool = False) -> Path:
    """A synthetic sibling clone: the rendered spoke plus its own verification."""
    repository = work / name
    argv = [sys.executable, "-I", "-B", str(CHECKER), "render"]
    argv += ["--template", str(STARTERS / "spoke"), "--image", image, "--out", str(repository)]
    run(*argv, *(["--dockerfile"] if dockerfile else []))
    shutil.copytree(FIXTURES / "adopter", repository, dirs_exist_ok=True)
    run("git", "init", "-q", cwd=repository)
    commit_all(repository, "adopt the workflow Dev Container")
    check(repository)
    return repository


def check(repository: Path, code: int = 0) -> None:
    run(sys.executable, "-I", "-B", str(CHECKER), "check", str(repository), expect=code)


def up(repository: Path, *extra: str) -> None:
    run(*CLI, "up", "--workspace-folder", str(repository), *extra)


def inside(repository: Path, *argv: str, code: int = 0) -> str:
    return run(*CLI, "exec", "--workspace-folder", str(repository), *argv, expect=code)


def layers(image: str) -> list[str]:
    return json.loads(
        run("docker", "image", "inspect", "--format", "{{json .RootFS.Layers}}", image)
    )


def expect_runs(repository: Path, image: str, *, overlay: bool) -> None:
    """The adopter's container is built on exactly this image and its verification passes."""
    label = f"label=devcontainer.local_folder={repository}"
    container = run("docker", "ps", "--quiet", "--filter", label).strip()
    expect(bool(container), "no running container for the adopter")
    running = run("docker", "inspect", "--format", "{{.Image}}", container).strip()
    pinned = layers(image)
    expect(layers(running)[: len(pinned)] == pinned, f"the container is not built on {image}")
    inside(repository, "test", "-d", OVERLAY, code=0 if overlay else 1)
    inside(repository, "python3", "scripts/verify.py")


def spoke(work: Path) -> None:
    state = load_state(work)
    repository = adopter(work, "spoke", state["base"])
    up(repository)
    expect_runs(repository, state["base"], overlay=False)
    (work / "image_arch").write_text(inside(repository, "uname", "-m"), encoding="utf-8")


def child(work: Path) -> None:
    state = load_state(work)
    repository = adopter(work, "child", state["base"], dockerfile=True)
    up(repository)
    expect_runs(repository, state["base"], overlay=True)
    # Publish the thin child as the adopter's next pin.
    dockerfile = repository / ".devcontainer" / "Dockerfile"
    run("docker", "build", "-t", "spoke-child-build", "-f", str(dockerfile), str(dockerfile.parent))
    _, digest, _ = publish_image("spoke-child-build", CHILD_REPOSITORY, "reviewed")
    state["child"] = f"{REGISTRY}/{CHILD_REPOSITORY}@{digest}"
    run("docker", "pull", "--quiet", state["child"])
    save_state(work, state)


def missing_digest(work: Path) -> None:
    repository = load_state(work)["base"].split("@")[0]
    run("docker", "pull", f"{repository}@sha256:{'0' * 64}", expect=None)


def floating(work: Path) -> None:
    image = load_state(work)["base"]
    config = work / "spoke" / ".devcontainer" / "devcontainer.json"
    original = config.read_text(encoding="utf-8")
    try:
        for reference in (f"{image.split('@')[0]}:reviewed", "@WORKFLOW_DEVCONTAINER_IMAGE@"):
            config.write_text(original.replace(image, reference), encoding="utf-8")
            check(work / "spoke", code=1)
    finally:
        config.write_text(original, encoding="utf-8")


def revert(work: Path) -> None:
    state = load_state(work)
    repository = work / "spoke"
    inside(
        repository,
        "bash",
        "-euc",
        "echo work > work.txt && git add -- work.txt && "
        "git -c user.name=Fixture -c user.email=fixture@example.invalid "
        "-c commit.gpgsign=false commit -qm 'contributor work'",
    )
    contributed = run("git", "rev-parse", "HEAD", cwd=repository).strip()

    config = repository / ".devcontainer" / "devcontainer.json"
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace(state["base"], state["child"]), encoding="utf-8")
    commit_all(repository, "move the image pin")
    check(repository)
    up(repository, "--remove-existing-container")
    expect_runs(repository, state["child"], overlay=True)

    run(
        "git",
        *IDENTITY,
        "-c",
        "commit.gpgsign=false",
        "revert",
        "--no-edit",
        "HEAD",
        cwd=repository,
    )
    expect(config.read_text(encoding="utf-8") == text, "the revert did not restore the pin")
    check(repository)
    up(repository, "--remove-existing-container")
    expect_runs(repository, state["base"], overlay=False)
    run("git", "merge-base", "--is-ancestor", contributed, "HEAD", cwd=repository)
    expect((repository / "work.txt").read_text() == "work\n", "the contributor's work is gone")


def governance(work: Path) -> None:
    try:
        registry_call("")
    except (urllib.error.URLError, ConnectionError):
        pass
    else:
        raise Failed("the registry must be stopped before the governance fixture")
    source = work / "governance-source"
    shutil.copytree(STARTERS / "governance", source)
    shutil.copytree(FIXTURES / "governance", source, dirs_exist_ok=True)
    run("git", "init", "-q", cwd=source)
    commit_all(source, "governance fixture")
    clone = work / "governance"
    run("git", "clone", "--quiet", "--no-hardlinks", str(source), str(clone))
    check(clone)
    up(clone)
    inside(clone, "python3", "scripts/check_policy.py")


def main(argv: list[str] | None = None) -> int:
    steps = {
        "spoke": spoke,
        "child": child,
        "missing-digest": missing_digest,
        "floating": floating,
        "revert": revert,
        "governance": governance,
    }
    parser = argparse.ArgumentParser(prog="adoption.py", description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=("publish", *steps))
    parser.add_argument("--work", type=Path, required=True)
    for architecture in PLATFORMS:
        parser.add_argument(f"--{architecture}", help="saved base image (publish only)")
    args = parser.parse_args(argv)

    work = args.work.resolve()
    # An empty credential store: every pull in this fixture is anonymous.
    config = work / "docker-config"
    config.mkdir(parents=True, exist_ok=True)
    os.environ["DOCKER_CONFIG"] = str(config)
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
    try:
        expect(not (config / "config.json").exists(), "the Docker configuration is not empty")
        if args.step == "publish":
            expect(bool(args.amd64 and args.arm64), "publish needs --amd64 and --arm64")
            publish(work, {"amd64": args.amd64, "arm64": args.arm64})
        else:
            steps[args.step](work)
    except (Failed, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"adoption: {args.step}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
