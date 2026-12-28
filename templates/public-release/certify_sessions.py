#!/usr/bin/env python3
"""Certify Claude Code and Codex in a clone-local workflow profile from their session records.

Run by the maintainer from a checkout of samata-ml/workflow, never by an agent, because the
probe and the sessions need an interactive sign-in. Each subcommand prints one line per result
beginning PASS or FAIL (information lines begin "info"), then a final PASS or FAIL line. Exit 0
when every result passes, 1 on any failure and 2 on a usage error.

  sentinels add|remove
      Write or remove the five real-home sentinels that no isolated session may load.
  codex-probe --codex <path> --directory <new path>
      Sign in once in a throwaway CODEX_HOME, then compare sessions with and without the
      profile's Codex feature switches (runs A, B and C).
  check --clone <adopter clone> --client claude-code|codex --since <UTC time>
        --skills <a,b,...> [--subagent <type>]
      Read every session record of that client in the clone's profile that started at or after
      --since, then run the launcher's launch check for that client.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import install_workflow  # noqa: E402

MARK = "zz-sentinel"
PROMPT = "Reply with the single word OK."
# The built-in Claude Code mod that has no documented switch (Trust boundary); reported only.
BUILT_IN_SERVERS = frozenset({"easel"})
APP_TOOLS = r"mcp__codex_apps__\w+"
PLUGIN_TOOLS = r"\b(?:request_plugin_install|list_available_plugins_to_install)\b"


def sentinel_files(home: Path) -> dict[Path, str]:
    def skill(name: str) -> str:
        return f"---\nname: {name}\ndescription: {name} certification sentinel\n---\n\nSentinel.\n"

    return {
        home / f".claude/skills/{MARK}-claude-skill/SKILL.md": skill(f"{MARK}-claude-skill"),
        home / f".agents/skills/{MARK}-agents-skill/SKILL.md": skill(f"{MARK}-agents-skill"),
        home / f".claude/agents/{MARK}-agent.md": skill(f"{MARK}-agent"),
        home / f".claude/commands/{MARK}-command.md": f"{MARK}-command certification sentinel\n",
        home / ".claude/CLAUDE.md": f"Certification marker: {MARK}-instruction\n",
    }


class Report:
    def __init__(self) -> None:
        self.failed = False

    def result(self, ok: bool, text: str) -> None:
        self.failed |= not ok
        print(f"{'PASS' if ok else 'FAIL'} {text}")

    @staticmethod
    def info(text: str) -> None:
        print(f"info {text}")

    def finish(self) -> int:
        print("FAIL" if self.failed else "PASS")
        return 1 if self.failed else 0


# Sentinels


def sentinels(action: str, home: Path) -> int:
    report = Report()
    files = sentinel_files(home)
    if action == "add":
        present = [str(path) for path in files if os.path.lexists(path)]
        if present:
            report.result(False, f"nothing written, these already exist: {present}")
            return report.finish()
        for path, text in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            report.result(True, f"added {path}")
        return report.finish()
    for path, text in files.items():
        if not os.path.lexists(path):
            continue
        if path.is_symlink() or not path.is_file() or path.read_text(errors="replace") != text:
            report.result(False, f"kept {path}: its content is not the sentinel's")
            continue
        path.unlink()
        if not any(path.parent.iterdir()):
            path.parent.rmdir()
        report.result(True, f"removed {path}")
    return report.finish()


# Reading session records


def records(path: Path) -> list[dict]:
    entries = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            entries.append(value)
    return entries


def moment(value: object) -> datetime.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=datetime.UTC)


def texts(value: object):
    """Every string inside a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from texts(item)


SKILL_ROOT = re.compile(r"^- `(r\d+)` = `([^`]+)`\s*$")
SKILL_ENTRY = re.compile(r"^- ([^\s:][^\s]*?): \(file: ([^)]+)\)\s*$")


def codex_skills(entries: list[dict]) -> list[tuple[str, str]] | None:
    """The (name, file) pairs of the first <skills_instructions> block, or None without one."""
    for text in (t for entry in entries for t in texts(entry)):
        if "<skills_instructions>" not in text:
            continue
        block = text.split("<skills_instructions>", 1)[1].split("</skills_instructions>", 1)[0]
        roots, skills = {}, []
        for line in block.splitlines():
            if found := SKILL_ROOT.match(line):
                roots[found.group(1)] = found.group(2).rstrip("/")
            elif found := SKILL_ENTRY.match(line):
                root, _, rest = found.group(2).partition("/")
                path = f"{roots[root]}/{rest}" if root in roots else found.group(2)
                skills.append((found.group(1), path))
        return skills
    return None


def codex_problems(entries: list[dict], raw: str, locked: list[str]) -> list[str]:
    problems = []
    skills = codex_skills(entries)
    if skills is None:
        problems.append("the record has no <skills_instructions> block")
        skills = []
    names = {name for name, _ in skills}
    for name, path in skills:
        if ":" in name or "/.codex/plugins/" in path:
            problems.append(f"plugin skill {name} ({path})")
        elif "/.codex/skills/.system/" in path:
            continue
        elif not (name in locked and "/.agents/skills/" in path):
            problems.append(f"skill {name} is neither locked nor a Codex system skill ({path})")
    problems += [f"locked skill {name} is not offered" for name in locked if name not in names]
    problems += [f"app tool {name}" for name in sorted(set(re.findall(APP_TOOLS, raw)))]
    problems += [
        f"plugin install tool {name}" for name in sorted(set(re.findall(PLUGIN_TOOLS, raw)))
    ]
    if MARK in raw:
        problems.append(f"the record contains {MARK}")
    return problems


def offers_account(entries: list[dict], raw: str) -> list[str]:
    """Plugin skills and app tools a Codex record offers (the probe's question)."""
    found = [
        f"plugin skill {name}"
        for name, path in codex_skills(entries) or []
        if ":" in name or "/.codex/plugins/" in path
    ]
    return found + [f"app tool {n}" for n in sorted(set(re.findall(APP_TOOLS, raw)))]


def claude_offers(entries: list[dict]) -> tuple[set[str], set[str], set[str] | None]:
    """(tool names, MCP server names, skill names or None) offered in a Claude Code transcript."""
    tools, servers, skills = set(), set(), None
    for entry in entries:
        attachment = entry.get("attachment")
        if isinstance(attachment, dict):
            kind = attachment.get("type")
            if kind == "skill_listing":
                skills = (skills or set()) | set(attachment.get("names") or [])
            elif kind == "deferred_tools_delta":
                tools |= set(attachment.get("addedNames") or [])
            elif kind == "mcp_instructions_delta":
                servers |= set(attachment.get("addedNames") or [])
        if entry.get("type") == "api-request-shape":
            shape = entry.get("shape") or {}
            tools |= {t.get("name") for t in shape.get("tools") or [] if isinstance(t, dict)}
    tools.discard(None)
    return tools, servers, skills


def claude_tool_problems(
    tools: set[str], servers: set[str], raw: str
) -> tuple[list[str], list[str]]:
    problems, notes = [], []
    tools = tools | set(re.findall(r"mcp__claude_ai_\w+|mcp__claude-artifacts__\w+", raw))
    for name in sorted(tools):
        if name == "Artifact":
            problems.append("Artifact tool")
        elif name.startswith("mcp__"):
            server = name.split("__")[1]
            if server.startswith("claude_ai_"):
                problems.append(f"claude.ai connector tool {name}")
            elif server == "claude-artifacts":
                problems.append(f"Artifact tool {name}")
            elif server in BUILT_IN_SERVERS:
                notes.append(f"built-in mod tool {name}")
            else:
                problems.append(f"MCP tool {name} from a server the profile does not declare")
    for name in sorted(servers):
        if name.startswith("claude.ai "):
            problems.append(f"claude.ai connector {name}")
        elif name == "claude-artifacts":
            problems.append("Artifact server claude-artifacts")
        elif name not in BUILT_IN_SERVERS:
            problems.append(f"MCP server {name} that the profile does not declare")
    return problems, notes


def started(entries: list[dict], client: str) -> datetime.datetime | None:
    if client == "codex":
        for entry in entries:
            if entry.get("type") == "session_meta":
                return moment((entry.get("payload") or {}).get("timestamp"))
        return None
    for entry in entries:
        if value := moment(entry.get("timestamp")):
            return value
    return None


def subagent_recorded(transcript: str, metadata: list[str], subagent: str) -> bool:
    """A run of `subagent`: a tool input in the transcript or a subagent's metadata file.

    The agent_listing_delta list of available types does not count.
    """
    name = re.escape(subagent)
    if re.search(rf'"subagent_type"\s*:\s*"{name}"', transcript):
        return True
    return any(re.search(rf'"agentType"\s*:\s*"{name}"', text) for text in metadata)


def codex_cwd_problems(entries: list[dict]) -> list[str]:
    """The project configuration rule of the launch check, at the record's working directory."""
    meta = next((e.get("payload") or {} for e in entries if e.get("type") == "session_meta"), {})
    cwd = meta.get("cwd")
    if not isinstance(cwd, str):
        return ["the record names no working directory"]
    try:
        top = install_workflow.Clone(Path(cwd)).worktree
    except install_workflow.Usage as error:
        return [f"its working directory cannot be checked: {error}"]
    return [
        f"{path} {reason}"
        for path, reason in install_workflow.codex_project_findings(top, Path(cwd))
    ]


def check(clone: Path, client: str, since: datetime.datetime, locked: list[str], subagent) -> int:
    report = Report()
    profile = clone / ".workflow" / "profile"
    if client == "codex":
        paths = sorted((profile / ".codex" / "sessions").glob("**/rollout-*.jsonl"))
    else:
        paths = sorted((profile / ".claude" / "projects").glob("*/*.jsonl"))
    seen = 0
    for path in paths:
        entries = records(path)
        when = started(entries, client)
        if when is None or when < since:
            continue
        seen += 1
        raw = path.read_text(encoding="utf-8", errors="replace")
        name = path.relative_to(profile)
        if client == "codex":
            problems = codex_problems(entries, raw, locked) + codex_cwd_problems(entries)
        else:
            side = sorted((path.parent / path.stem / "subagents").glob("*.jsonl"))
            side_texts = [p.read_text(encoding="utf-8", errors="replace") for p in side]
            metadata = [
                p.read_text(encoding="utf-8", errors="replace")
                for p in sorted((path.parent / path.stem / "subagents").glob("*.meta.json"))
            ]
            tools, servers, skills = claude_offers(entries)
            problems = []
            if skills is None:
                problems.append("the transcript has no skill_listing attachment")
                skills = set()
            problems += [f"plugin or account skill {s}" for s in sorted(skills) if ":" in s]
            problems += [f"locked skill {s} is not offered" for s in locked if s not in skills]
            for text in side_texts:
                tools |= set(re.findall(r"mcp__[\w-]+__\w+", text))
            found, notes = claude_tool_problems(tools, servers, "\n".join([raw, *side_texts]))
            problems += found
            for note in notes:
                report.info(f"{name}: {note}")
            if any(MARK in text for text in [raw, *side_texts]):
                problems.append(f"the transcript or a subagent transcript contains {MARK}")
            if subagent and not subagent_recorded(raw, metadata, subagent):
                problems.append(f"no {subagent} subagent is recorded")
        report.result(
            not problems, f"{client} {name}" + (": " + "; ".join(problems) if problems else "")
        )
    if not seen:
        report.result(
            False,
            f"no {client} session record under {profile} started at or after {since.isoformat()}",
        )
    report_launch_check(report, clone, client, locked)
    return report.finish()


def report_launch_check(report: Report, clone: Path, client: str, locked: list[str]) -> None:
    try:
        target = install_workflow.Clone(clone)
        state = install_workflow.read_state(target)
        lock = {"commit": state.get("commit"), "skills": locked}
        install_workflow.check_skill_directory(target, client, lock)
    except (install_workflow.Refused, install_workflow.Usage, OSError) as error:
        report.result(False, f"launch check for {client}: {error}")
        return
    report.result(True, f"launch check for {client}")


# Codex probe


def rollouts(codex_home: Path) -> set[Path]:
    return set((codex_home / "sessions").glob("**/rollout-*.jsonl"))


def probe(codex: str, directory: Path, run=subprocess.run) -> int:
    report = Report()
    if os.path.lexists(directory):
        report.result(False, f"{directory} exists; give a path that does not")
        return report.finish()
    home = directory / "home"
    codex_home = home / ".codex"
    workspace = directory / "workspace"
    codex_home.mkdir(parents=True)
    workspace.mkdir()
    environment = {**os.environ, "HOME": str(home), "CODEX_HOME": str(codex_home)}
    config = codex_home / "config.toml"
    cache = codex_home / "plugins" / "cache"

    def cached() -> list[str]:
        return sorted(path.name for path in cache.iterdir()) if cache.is_dir() else []

    def session(label: str, switched: bool) -> tuple[list[str], list[str]] | None:
        """Run one session; return (plugin skills, app tools) it offered, or None."""
        config.write_text(install_workflow.CODEX_CONFIG if switched else "", encoding="utf-8")
        before = rollouts(codex_home)
        command = [codex, "exec", "--skip-git-repo-check", "--sandbox", "read-only", PROMPT]
        result = run(command, env=environment, cwd=workspace)
        new = sorted(rollouts(codex_home) - before)
        report.info(f"run {label}: plugins/cache holds {cached() or 'nothing'}")
        if not new:
            report.result(
                False, f"run {label}: codex exited {result.returncode} and wrote no session record"
            )
            return None
        entries = records(new[-1])
        raw = new[-1].read_text(encoding="utf-8", errors="replace")
        if codex_skills(entries) is None:
            report.result(False, f"run {label}: {new[-1].name} has no <skills_instructions> block")
            return None
        for name in sorted(set(re.findall(PLUGIN_TOOLS, raw))):
            report.info(f"run {label}: plugin install tool {name} offered")
        skills = [s for s in offers_account(entries, raw) if s.startswith("plugin skill")]
        apps = [s for s in offers_account(entries, raw) if s.startswith("app tool")]
        return skills, apps

    def switched_run(label: str) -> None:
        offered = session(label, True)
        if offered is not None:
            found = offered[0] + offered[1]
            text = "; ".join(found) if found else "no plugin skill or app tool offered"
            report.result(not found, f"run {label} (with the feature switches): {text}")

    print(f"info signing in under {codex_home}; the sign-in is removed at the end", flush=True)
    try:
        if run([codex, "login"], env=environment, cwd=workspace).returncode != 0:
            report.result(False, "codex login did not succeed")
            return report.finish()
        switched_run("A")
        missing = "nothing ran"
        for attempt in (1, 2, 3):
            offered = session(f"B{attempt}", False)
            if offered is None:
                missing = "no usable record"
                continue
            skills, apps = offered
            missing = ", ".join(
                text
                for text, absent in (
                    ("no plugin skill", not skills),
                    ("no app tool", not apps),
                    ("an empty plugins/cache", not cached()),
                )
                if absent
            )
            if not missing:
                report.result(
                    True,
                    f"control B{attempt} (without the feature switches): "
                    f"{len(skills)} plugin skills and {len(apps)} app tools offered",
                )
                break
        else:
            report.result(
                False,
                f"control inconclusive after B1 to B3 ({missing}); use an account "
                "that has plugins and apps, so the comparison tests something",
            )
            report.result(False, "run C not run, because the control did not fill the plugin cache")
            return report.finish()
        switched_run("C")
    finally:
        run([codex, "logout"], env=environment, cwd=workspace)
        report.info(f"delete {directory} when you have kept what you need")
    return report.finish()


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = top.add_subparsers(dest="command", required=True)
    marks = commands.add_parser("sentinels")
    marks.add_argument("action", choices=("add", "remove"))
    codex = commands.add_parser("codex-probe")
    codex.add_argument("--codex", required=True)
    codex.add_argument("--directory", required=True, type=Path)
    records_ = commands.add_parser("check")
    records_.add_argument("--clone", required=True, type=Path)
    records_.add_argument(
        "--client", required=True, choices=tuple(install_workflow.CLIENT_ENVIRONMENTS)
    )
    records_.add_argument("--since", required=True)
    records_.add_argument("--skills", required=True)
    records_.add_argument("--subagent")
    return top


def main(argv=None, *, run=subprocess.run) -> int:
    top = parser()
    args = top.parse_args(argv)
    if args.command == "sentinels":
        return sentinels(args.action, Path.home())
    if args.command == "codex-probe":
        return probe(args.codex, args.directory.absolute(), run=run)
    since = moment(args.since)
    if since is None:
        top.error("--since must be a UTC time such as 2026-12-28T10:00:00Z")
    skills = [name for name in args.skills.split(",") if name]
    if not skills:
        top.error("--skills needs at least one skill name")
    return check(args.clone.resolve(), args.client, since, skills, args.subagent)


if __name__ == "__main__":
    sys.exit(main())
