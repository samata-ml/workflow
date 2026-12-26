#!/usr/bin/env python3
"""Legacy transition rehearsal and cut-hold check (docs/devcontainer-retirement.md).

    legacy.py rehearse --source CLONE --work NEW_DIR
    legacy.py check --ledger FILE --checkout CLONE

`rehearse` needs git, Bun, Python 3, Node with npm and npx, and a local Docker daemon. It works
only in disposable clones under NEW_DIR and prints one evidence block. `check` reads a cut ledger and
the protected documents it names, and prints a HOLD line for each unresolved item. Both exit 1
on any failure or hold and 2 on a usage error.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SIBLINGS = ("governance", "web-ml", "app", "datasets")
DISPOSITIONS = ("successor", "retain")
CLI = ("npx", "--yes", "@devcontainers/cli@0.89.0")
IDENTITY = (
    "-c",
    "user.name=Rehearsal",
    "-c",
    "user.email=rehearsal@example.invalid",
    "-c",
    "commit.gpgsign=false",
)
PLAN = "specification/plans/rehearsal-inflight.md"
ARCHIVE = "specification/plans/archive/rehearsal-done.md"
CITED = "docs/rehearsal-evidence.md"
PINS = "rehearsal.pins"
CONFIG = ".devcontainer/devcontainer.json"
LOCK = "devcontainer/base/toolchain.lock.json"
LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)\s]+)\)")
STAMP = "2026-01-01T00:00:00Z"

# Run in the contributor container: an ordinary clone, the hook set by post-create, the
# formatters from the image and no skill links in the container user's home.
CONTRIBUTOR = """
test "$(git rev-parse --git-dir)" = .git
test "$(git worktree list --porcelain | grep -c '^worktree ')" = 1
test "$(git config --get core.hooksPath)" = .githooks
command -v dprint
command -v ruff
for link in .agents/skills .claude/skills .gemini/config/skills; do test ! -e "$HOME/$link"; done
"""

INFLIGHT = f"""# Rehearsal in-flight plan

**Status:** draft | **Updated:** {STAMP}
**Authors:** Rehearsal (synthetic) | **Created:** {STAMP}
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal

A synthetic private plan that is in flight at the cut.

## Scope

One synthetic file.

## Required reading

None beyond this plan.

## Codebase context

Synthetic.

## Technical decisions

| Decision | Chosen approach |
| -------- | --------------- |
| Lane     | Legacy          |

## Specification changes

- [ ] None

## Implementation tasks

### T1 — Synthetic work

- **Depends on:** None
- **Risk:** routine
- **Likely files:** `rehearsal/`
- **Must not touch:** None
- **Implementation:** None; the rehearsal never implements it.
- **Acceptance criteria:**
  - [ ] Synthetic.
- **Verification:** `bun run plans:check`.
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] Done.

## Risks and open questions

- **Blocking:** None

## Escalations

None.

## Review fixes

None.

## Implementation and verification log

| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| ---------- | ---- | ------------- | ----------------------------- |
| —          | —    | —             | —                             |

## Plan review history

| Reviewed (UTC) | Agent (model) | Decision | Findings |
| -------------- | ------------- | -------- | -------- |

## Change log

| When (UTC) | Change | Reason |
| ---------- | ------ | ------ |
"""

ARCHIVED = f"""# Rehearsal archived plan

**Status:** archived | **Updated:** {STAMP}
**Authors:** Rehearsal (synthetic) | **Created:** {STAMP}
**Verified by:** Rehearsal (synthetic) | **Verified:** {STAMP} | **Verification:** approved
**Verified hash:** sha256:{"0" * 64}
**Implementation verified by:** Rehearsal (synthetic) | **Implementation verified:** {STAMP}

## Goal

A synthetic archived plan whose evidence is
[cited here](../../../{CITED}#recorded-result).
"""

EVIDENCE = """# Rehearsal evidence

## Recorded result

Synthetic evidence that the archived plan cites.
"""


class Failed(Exception):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def anchors(text: str) -> set[str]:
    """The heading anchors of a Markdown document, in GitHub's form."""
    found: dict[str, int] = {}
    result = set()
    for heading in re.findall(r"^#{1,6}\s+(.+?)\s*$", text, re.M):
        slug = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        count = found.get(slug, 0)
        found[slug] = count + 1
        result.add(f"{slug}-{count}" if count else slug)
    return result


def citation_holds(checkout: Path, record: dict) -> list[str]:
    """Holds for one protected document: its bytes and every relative link in it."""
    name = record.get("path", "")
    document = checkout / name
    if not name or not document.is_file():
        return [f"HOLD protected {name or '(no path)'}: the document is missing"]
    holds = []
    if sha256(document) != record.get("sha256"):
        holds.append(f"HOLD protected {name}: the bytes differ from the recorded sha256")
    for target in LINK.findall(document.read_text(encoding="utf-8")):
        if re.match(r"[a-z][a-z0-9+.-]*:", target):
            continue
        file, _, anchor = target.partition("#")
        linked = (document.parent / file) if file else document
        if not linked.exists():
            holds.append(f"HOLD protected {name}: broken link {target}")
        elif anchor and linked.suffix == ".md":
            if anchor not in anchors(linked.read_text(encoding="utf-8")):
                holds.append(f"HOLD protected {name}: missing anchor {target}")
    return holds


def holds(ledger: dict, checkout: Path) -> list[str]:
    """Every reason to hold the cut; an empty list means the ledger is complete."""
    records = ledger.get("records", [])
    result = []
    for record in records:
        label = f"HOLD record {record.get('kind', '?')} {record.get('name', '?')}"
        for field in ("revision", "entryPoints", "evidence"):
            if not record.get(field):
                result.append(f"{label}: no {field}")
        if record.get("disposition") not in DISPOSITIONS:
            result.append(f"{label}: no disposition (successor or retain)")
        elif not record.get("decision"):
            result.append(f"{label}: no approved decision")
    listed = {record.get("name") for record in records if record.get("kind") == "sibling"}
    result += [f"HOLD record sibling {name}: not listed" for name in SIBLINGS if name not in listed]
    if not ledger.get("protected"):
        result.append("HOLD ledger: no protected documents listed")
    for record in ledger.get("protected", []):
        result += citation_holds(checkout, record)
    return result


def synthetic_ledger(private: Path, revision: str) -> dict:
    def record(kind: str, name: str, entry: str) -> dict:
        return {
            "kind": kind,
            "name": name,
            "revision": revision,
            "entryPoints": [entry],
            "disposition": "retain",
            "decision": "synthetic: keep the pinned lane through closure",
            "evidence": "synthetic",
        }

    return {
        "format": 1,
        "records": [
            record("plan", "rehearsal-inflight", "bun run plans:check"),
            record("request", "rehearsal-request", "bun run plans:records"),
            *(record("sibling", name, "bun run verify") for name in SIBLINGS),
        ],
        "protected": [{"path": ARCHIVE, "sha256": sha256(private / ARCHIVE)}],
    }


class Rehearsal:
    def __init__(self, source: Path, work: Path) -> None:
        self.source = source
        self.work = work
        self.public = work / "public"
        self.private = work / "private"
        self.linked = work / "private-linked"
        self.log = work / "rehearsal.log"
        self.checks: dict[str, str] = {}
        self.env = {k: v for k, v in os.environ.items() if k != "SSH_AUTH_SOCK"}
        self.env["GIT_CONFIG_GLOBAL"] = os.devnull
        self.contributor_env = dict(self.env)

    def run(
        self,
        *argv: str,
        cwd: Path | None = None,
        env: dict | None = None,
        timeout: int = 3600,
    ) -> str:
        """Run a command, append its output to the log and return stdout."""
        with self.log.open("a", encoding="utf-8") as log:
            log.write(f"$ {' '.join(argv)}  (in {cwd or self.work})\n")
            log.flush()
            result = subprocess.run(
                argv,
                cwd=cwd or self.work,
                env=env or self.env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            log.write(result.stdout + result.stderr)
        if result.returncode:
            tail = "\n".join((result.stdout + result.stderr).splitlines()[-40:])
            raise Failed(f"exit {result.returncode}: {' '.join(argv)}\n{tail}")
        return result.stdout

    def git(self, repository: Path, *argv: str) -> str:
        return self.run("git", "-C", str(repository), *argv, timeout=600)

    def step(self, name: str, action) -> None:
        print(f"rehearsal: {name}", flush=True)
        self.checks[name] = "FAIL"
        action()
        self.checks[name] = "PASS"

    def clone(self, target: Path, revision: str) -> None:
        self.run("git", "clone", "--quiet", "--no-local", str(self.source), str(target))
        self.git(target, "checkout", "--quiet", "--detach", revision)

    def prepare_private(self, revision: str) -> None:
        """The pinned legacy checkout: host install, synthetic plans, hook step and a worktree."""
        private = self.private
        self.clone(private, revision)
        # The legacy host install; the linked worktree uses the primary checkout's Prettier.
        self.run("npm", "ci", cwd=private, timeout=600)
        self.git(private, "checkout", "--quiet", "-B", "plan/rehearsal-inflight")
        for name, text in ((PLAN, INFLIGHT), (ARCHIVE, ARCHIVED), (CITED, EVIDENCE)):
            (private / name).parent.mkdir(parents=True, exist_ok=True)
            (private / name).write_text(text, encoding="utf-8")
        index = private / "specification/plans/README.md"
        row = (
            "| [rehearsal-done.md](archive/rehearsal-done.md) | archived | Rehearsal (synthetic) "
            "| Rehearsal (synthetic) | Synthetic archived plan. |"
        )
        index.write_text(
            index.read_text(encoding="utf-8").replace("| --- |\n", f"| --- |\n{row}\n", 1),
            encoding="utf-8",
        )
        gate = ("bun", "run", "plans:review")
        who = ("--model", "synthetic")
        self.run(
            *gate,
            "submit",
            PLAN,
            "--agent",
            "Author",
            *who,
            "--description",
            "Synthetic in-flight plan.",
            cwd=private,
        )
        self.run(
            *gate,
            "approve",
            PLAN,
            "--agent",
            "Reviewer",
            *who,
            "--summary",
            "Synthetic",
            cwd=private,
        )
        self.git(private, "add", "--", "specification", "docs")
        self.git(private, *IDENTITY, "commit", "--quiet", "-m", "synthetic legacy fixtures")
        self.git(private, "update-ref", "refs/rehearsal/evidence", "HEAD")
        # The legacy manual step, and a linked-worktree session on the plan branch.
        self.git(private, "config", "core.hooksPath", ".githooks")
        self.git(private, "checkout", "--quiet", "--detach")
        self.git(private, "worktree", "add", "--quiet", str(self.linked), "plan/rehearsal-inflight")
        ledger = synthetic_ledger(private, self.git(private, "rev-parse", "HEAD").strip())
        (self.work / "ledger.json").write_text(json.dumps(ledger, indent="\t") + "\n")

    def snapshot(self, repository: Path) -> str:
        return "".join(
            self.git(repository, *argv)
            for argv in (
                ("for-each-ref",),
                ("rev-parse", "HEAD"),
                ("worktree", "list", "--porcelain"),
                ("status", "--porcelain"),
                ("config", "--local", "--list"),
            )
        )

    def private_evidence(self) -> str:
        files = (self.private / name for name in (PLAN, ARCHIVE, CITED))
        return self.snapshot(self.private) + "".join(sha256(path) for path in files)

    def check_ledger(self) -> None:
        ledger = json.loads((self.work / "ledger.json").read_text())
        found = holds(ledger, self.private)
        if found:
            raise Failed("\n".join(found))

    def hold_broken_link(self) -> None:
        broken = self.work / "broken-link"
        shutil.copytree(self.private, broken, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        (broken / CITED).unlink()
        self.expect_hold(json.loads((self.work / "ledger.json").read_text()), broken, ARCHIVE)

    def hold_missing_disposition(self) -> None:
        ledger = json.loads((self.work / "ledger.json").read_text())
        del ledger["records"][0]["disposition"]
        self.expect_hold(ledger, self.private, "rehearsal-inflight")

    def expect_hold(self, ledger: dict, checkout: Path, named: str) -> None:
        found = holds(ledger, checkout)
        print("\n".join(found))
        if len(found) != 1 or named not in found[0]:
            raise Failed(f"expected one hold naming {named}, got: {found}")

    def verify_private(self) -> None:
        for argv in (
            ("plans:check",),
            ("plans:review", "check", PLAN, "--require-ready"),
            ("git:status",),
            ("verify",),
        ):
            output = self.run("bun", "run", *argv, cwd=self.linked)
            if argv == ("git:status",) and "plan/rehearsal-inflight" not in output:
                raise Failed("git:status does not report the in-flight plan branch")
        self.check_ledger()

    def isolate_contributor(self, config: Path) -> None:
        """Credential-free client settings: no agent, Git identity or Docker credential."""
        env = self.contributor_env
        if not env.get("DOCKER_HOST"):
            host = self.run(
                "docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
            )
            env["DOCKER_HOST"] = host.strip()
        buildx = Path(env.get("HOME", "/")) / ".docker" / "cli-plugins" / "docker-buildx"
        (config / "cli-plugins").mkdir()
        if buildx.exists():
            (config / "cli-plugins" / "docker-buildx").symlink_to(buildx)
        env["DOCKER_CONFIG"] = str(config)

    def up(self, *extra: str) -> None:
        self.run(
            *CLI,
            "up",
            "--workspace-folder",
            str(self.public),
            *extra,
            env=self.contributor_env,
        )

    def inside(self, script: str) -> str:
        return self.run(
            *CLI,
            "exec",
            "--workspace-folder",
            str(self.public),
            "bash",
            "-euc",
            script,
            env=self.contributor_env,
        )

    def commit_inside(self, message: str, *paths: str) -> str:
        identity = " ".join(f"'{part}'" for part in IDENTITY)
        self.inside(f"git add -- {' '.join(paths)} && git {identity} commit -qm '{message}'")
        return self.git(self.public, "rev-parse", "HEAD").strip()

    def verify_contributor(self) -> None:
        self.inside(CONTRIBUTOR + "bun run verify")

    def cutover(self, revision: str) -> None:
        """One commit that changes the configuration and records the pins it was tested with."""
        config = self.public / CONFIG
        # Inserted as Prettier writes it, so the commit hook leaves the pinned bytes alone.
        text = config.read_text(encoding="utf-8")
        anchor = '\t"remoteUser": "vscode",\n'
        if anchor not in text:
            raise Failed(f"{CONFIG} has no remoteUser line to cut over after")
        added = '\t"containerEnv": {\n\t\t"WORKFLOW_CUTOVER": "rehearsal"\n\t},\n'
        config.write_text(text.replace(anchor, anchor + added, 1), encoding="utf-8")
        pins = (
            f"revision={revision}\nlockSha256={sha256(self.public / LOCK)}\n"
            f"configSha256={sha256(config)}\n"
        )
        (self.public / PINS).write_text(pins, encoding="utf-8")
        self.commit_inside("apply the fixture cutover", CONFIG, PINS)
        self.up("--remove-existing-container")
        self.inside('test "$WORKFLOW_CUTOVER" = rehearsal')
        for key, path in (("lockSha256", LOCK), ("configSha256", CONFIG)):
            if f"{key}={sha256(self.public / path)}\n" not in (self.public / PINS).read_text():
                raise Failed(f"the committed {path} differs from its pin")

    def revert(self, original: bytes) -> None:
        self.git(self.public, *IDENTITY, "revert", "--no-edit", "HEAD")
        if (self.public / CONFIG).read_bytes() != original or (self.public / PINS).exists():
            raise Failed("the revert did not restore the configuration and remove the pins")
        self.up("--remove-existing-container")
        self.inside('test -z "${WORKFLOW_CUTOVER:-}"')

    def kept(self, contributed: str, work: str) -> None:
        self.git(self.public, "merge-base", "--is-ancestor", contributed, "HEAD")
        if (self.public / "rehearsal-work.txt").read_text() != work:
            raise Failed("the contributor's work changed")

    def unchanged(self, before: tuple[str, str]) -> None:
        for label, was, now in (
            ("source", before[0], self.snapshot(self.source)),
            ("private evidence", before[1], self.private_evidence()),
        ):
            if was != now:
                raise Failed(f"the {label} refs, worktrees or files changed")

    def remove_containers(self) -> None:
        label = f"label=devcontainer.local_folder={self.public}"
        found = self.run(
            "docker", "ps", "--all", "--quiet", "--filter", label, env=self.contributor_env
        ).split()
        if found:
            self.run("docker", "rm", "--force", *found, env=self.contributor_env)

    def rehearse(self, config: Path) -> None:
        revision = self.git(self.source, "rev-parse", "HEAD").strip()
        source = self.snapshot(self.source)
        self.head = revision
        self.step("prepare_private", lambda: self.prepare_private(revision))
        self.clone(self.public, revision)
        original = (self.public / CONFIG).read_bytes()
        before = (source, self.private_evidence())
        self.step("hold_broken_link", self.hold_broken_link)
        self.step("hold_missing_disposition", self.hold_missing_disposition)
        self.step("private_verify", self.verify_private)
        self.isolate_contributor(config)
        try:
            self.step("contributor_up", self.up)
            self.step("contributor_verify", self.verify_contributor)
            # Names the revision: a source that is itself a rehearsal's contributor clone
            # already holds this file, and the commit needs a change.
            work = f"contributor work on {revision}\n"
            (self.public / "rehearsal-work.txt").write_text(work)
            contributed = self.commit_inside("contributor work", "rehearsal-work.txt")
            self.step("cutover_applied", lambda: self.cutover(revision))
            self.step("cutover_reverted", lambda: self.revert(original))
            self.step("contributor_verify_after_revert", self.verify_contributor)
            self.step("private_verify_after_revert", self.verify_private)
            self.step("contributor_commit_kept", lambda: self.kept(contributed, work))
            self.step("source_and_evidence_unchanged", lambda: self.unchanged(before))
        finally:
            self.remove_containers()

    def evidence(self, passed: bool) -> str:
        def version(*argv: str) -> str:
            try:
                return self.run(*argv, env=self.contributor_env, timeout=120).strip()
            except (Failed, OSError, subprocess.TimeoutExpired):
                return "unavailable"

        lines = [
            "workflow-legacy-rehearsal v1",
            f"head={getattr(self, 'head', 'unknown')}",
            f"host={platform.system()} {platform.mac_ver()[0] or platform.release()} "
            f"{platform.machine()}",
            f"docker_server_version={version('docker', 'version', '--format', '{{.Server.Version}}')}",
            *(f"check.{name}={result}" for name, result in self.checks.items()),
            f"result={'PASS' if passed else 'FAIL'}",
        ]
        return "\n".join(lines) + "\n"


def rehearse(source: Path, work: Path) -> int:
    work.mkdir(parents=True)
    rehearsal = Rehearsal(source.resolve(), work.resolve())
    passed = False
    with tempfile.TemporaryDirectory(prefix="rehearsal-docker-") as config:
        try:
            rehearsal.rehearse(Path(config))
            passed = True
        except (Failed, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            print(f"legacy: {exc}", file=sys.stderr)
        block = rehearsal.evidence(passed)
    (rehearsal.work / "evidence.txt").write_text(block, encoding="utf-8")
    print(block, end="")
    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="legacy.py", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("rehearse", help="run the rehearsal in disposable clones")
    run.add_argument("--source", type=Path, required=True)
    run.add_argument("--work", type=Path, required=True)
    check = commands.add_parser("check", help="report every reason to hold the cut")
    check.add_argument("--ledger", type=Path, required=True)
    check.add_argument("--checkout", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.command == "rehearse":
        if not (args.source / ".git").exists():
            parser.error("--source is not a Git checkout")
        if args.work.exists():
            parser.error("--work already exists; name a new directory")
        return rehearse(args.source, args.work)
    try:
        ledger = json.loads(args.ledger.read_text(encoding="utf-8"))
        found = holds(ledger, args.checkout)
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        print(f"legacy: cannot read the ledger: {exc}", file=sys.stderr)
        return 1
    for line in found:
        print(line)
    print("HOLD" if found else "PASS")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
