import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import certify_sessions  # noqa: E402
import install_workflow  # noqa: E402

LOCKED = ["alpha", "beta"]
SINCE = "2026-12-28T10:00:00Z"


def rollout(
    profile: Path,
    skills: list[tuple[str, str]],
    tools=(),
    when="2026-12-28T10:30:00.000Z",
    extra="",
    name="rollout-2026-12-28T10-30-00-a.jsonl",
    instructions=True,
    cwd=None,
    top_level=(),
) -> Path:
    """Write a Codex rollout in the format observed with codex-cli 0.180.0."""
    roots = {
        "r0": profile / ".agents/skills",
        "r1": profile / ".codex/skills/.system",
        "r2": profile / ".codex/plugins/cache/openai-curated-remote",
    }
    lines = ["<skills_instructions>", "## Skills", "### Available skills"]
    lines += [f"- `{key}` = `{value}`" for key, value in roots.items()]
    lines += [f"- {skill}: (file: {path})" for skill, path in skills]
    lines.append("</skills_instructions>")
    entries = [
        {
            "type": "session_meta",
            "payload": {
                "timestamp": when,
                "cli_version": "0.180.0",
                "cwd": str(cwd or profile.parents[1]),
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "additional_tools",
                "tools": [{"type": "namespace", "name": "functions", "tools": [{"name": "exec"}]}],
            },
        },
    ]
    if instructions:
        entries.append(
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "developer",
                    "content": [{"type": "input_text", "text": "\n".join(lines)}],
                },
            }
        )
    entries.append(
        {
            "type": "world_state",
            "payload": {
                "state": {"tools": {t: "" for t in tools}, "top_level_tools": list(top_level)}
            },
        }
    )
    if extra:
        entries.append({"type": "event_msg", "payload": {"text": extra}})
    path = profile / ".codex/sessions/2026/12/28" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return path


LOCKED_CODEX = [
    ("alpha", "r0/alpha/SKILL.md"),
    ("beta", "r0/beta/SKILL.md"),
    ("imagegen", "r1/imagegen/SKILL.md"),
]


def transcript(
    profile: Path,
    skills=("alpha", "beta", "dataviz"),
    tools=("Bash", "Read"),
    servers=(),
    when="2026-12-28T10:31:00.000Z",
    extra="",
    session="s1",
    subagent_text=None,
    listing=True,
    meta=None,
    scout_call=False,
    agent_listing=("codebase-scout",),
) -> Path:
    """Write a Claude Code transcript in the format observed with Claude Code 2.1.358."""
    entries = [{"type": "mode", "timestamp": when}]
    if listing:
        entries.append(
            {"type": "attachment", "attachment": {"type": "skill_listing", "names": list(skills)}}
        )
    entries.append(
        {
            "type": "attachment",
            "attachment": {
                "type": "deferred_tools_delta",
                "addedNames": [t for t in tools if t.startswith("mcp__")],
            },
        }
    )
    entries.append(
        {
            "type": "attachment",
            "attachment": {"type": "mcp_instructions_delta", "addedNames": list(servers)},
        }
    )
    entries.append(
        {
            "type": "api-request-shape",
            "shape": {"tools": [{"name": t} for t in tools if not t.startswith("mcp__")]},
        }
    )
    entries.append(
        {
            "type": "attachment",
            "attachment": {"type": "agent_listing_delta", "addedTypes": list(agent_listing)},
        }
    )
    if scout_call:
        entries.append(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Agent",
                            "input": {"subagent_type": "codebase-scout"},
                        }
                    ]
                },
            }
        )
    if extra:
        entries.append({"type": "user", "message": {"content": extra}})
    directory = profile / ".claude/projects/-adopter"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{session}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    side = directory / session / "subagents"
    if subagent_text is not None:
        side.mkdir(parents=True, exist_ok=True)
        (side / "agent-1.jsonl").write_text(subagent_text, encoding="utf-8")
    if meta is not None:
        side.mkdir(parents=True, exist_ok=True)
        (side / "agent-1.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return path


class Captured(unittest.TestCase):
    def run_main(self, *argv, run=subprocess.run):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                code = certify_sessions.main(list(argv), run=run)
            except SystemExit as error:
                code = error.code
        return code, out.getvalue()


class CheckTests(Captured):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.clone = Path(temporary.name).resolve() / "adopter"
        self.profile = self.clone / ".workflow/profile"
        self.profile.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.clone)], check=True)
        # The launch check is tested in test_install_workflow.py; here it is a seam.
        patched = mock.patch.object(
            certify_sessions,
            "report_launch_check",
            side_effect=lambda report, *_: report.result(True, "launch check"),
        )
        self.launch = patched.start()
        self.addCleanup(patched.stop)

    def check(self, client, *extra):
        return self.run_main(
            "check",
            "--clone",
            str(self.clone),
            "--client",
            client,
            "--since",
            SINCE,
            "--skills",
            ",".join(LOCKED),
            *extra,
        )

    def test_a_codex_record_with_only_locked_and_system_skills_passes(self):
        rollout(self.profile, LOCKED_CODEX, tools=("message_user",))
        code, out = self.check("codex")
        self.assertEqual(code, 0, out)
        self.assertTrue(out.splitlines()[0].startswith("PASS codex .codex/sessions/"), out)
        self.assertEqual(out.splitlines()[-1], "PASS")

    def test_codex_records_offering_account_content_fail(self):
        plugin = "r2/google-drive/0.1.32/skills/google-docs/SKILL.md"
        cases = {
            "google-drive:google-docs": dict(
                skills=[*LOCKED_CODEX, ("google-drive:google-docs", plugin)]
            ),
            ".codex/plugins/": dict(skills=[*LOCKED_CODEX, ("docs", plugin)]),
            "mcp__codex_apps__google_drive": dict(
                skills=LOCKED_CODEX, tools=("mcp__codex_apps__google_drive",)
            ),
            "locked skill beta": dict(skills=LOCKED_CODEX[:1]),
            "<skills_instructions>": dict(skills=LOCKED_CODEX, instructions=False),
            "zz-sentinel": dict(skills=LOCKED_CODEX, extra="zz-sentinel-agents-skill"),
            "neither locked nor": dict(skills=[*LOCKED_CODEX, ("gamma", "r0/gamma/SKILL.md")]),
        }
        for reason, options in cases.items():
            with self.subTest(reason):
                for old in self.profile.glob(".codex/sessions/**/*.jsonl"):
                    old.unlink()
                rollout(self.profile, **options)
                code, out = self.check("codex")
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL codex", out)
                self.assertIn(reason, out)
                self.assertEqual(out.splitlines()[-1], "FAIL")

    def test_a_claude_code_transcript_with_only_built_in_tools_passes(self):
        transcript(
            self.profile,
            tools=("Bash", "Read", "mcp__easel__chart"),
            servers=("easel",),
            scout_call=True,
            subagent_text='{"type": "user"}\n',
        )
        code, out = self.check("claude-code", "--subagent", "codebase-scout")
        self.assertEqual(code, 0, out)
        self.assertIn(
            "info .claude/projects/-adopter/s1.jsonl: built-in mod tool mcp__easel__chart", out
        )

    def test_claude_code_transcripts_offering_account_content_fail(self):
        cases = {
            "mcp__claude_ai_Notion__authenticate": dict(
                tools=("Bash", "mcp__claude_ai_Notion__authenticate")
            ),
            "claude.ai Claude Docs": dict(servers=("claude.ai Claude Docs",)),
            "mcp__claude-artifacts__publish_version": dict(
                tools=("mcp__claude-artifacts__publish_version",)
            ),
            "mcp__other__tool": dict(tools=("mcp__other__tool",)),
            "anthropic-skills:docx": dict(skills=("alpha", "beta", "anthropic-skills:docx")),
            "skill_listing": dict(listing=False),
            "locked skill alpha": dict(skills=("beta",)),
            "zz-sentinel": dict(subagent_text="zz-sentinel-agent\n"),
        }
        for reason, options in cases.items():
            with self.subTest(reason):
                for old in self.profile.glob(".claude/projects/*/*.jsonl"):
                    old.unlink()
                transcript(self.profile, session=f"s-{len(reason)}-{reason[:3]}", **options)
                code, out = self.check("claude-code")
                self.assertEqual(code, 1, out)
                self.assertIn(reason, out)

    def test_a_subagent_run_counts_from_its_metadata_but_not_from_the_listing(self):
        transcript(self.profile, meta={"agentType": "codebase-scout"})
        self.assertEqual(self.check("claude-code", "--subagent", "codebase-scout")[0], 0)
        (self.profile / ".claude/projects/-adopter/s1/subagents/agent-1.meta.json").unlink()
        code, out = self.check("claude-code", "--subagent", "codebase-scout")
        self.assertEqual(code, 1, out)
        self.assertIn("no codebase-scout subagent is recorded", out)

    def test_plugin_install_tools_and_listed_app_tools_fail(self):
        for reason, options in (
            ("plugin install tool request_plugin_install", dict(tools=("request_plugin_install",))),
            ("app tool mcp__codex_apps__sites", dict(top_level=("mcp__codex_apps__sites",))),
        ):
            with self.subTest(reason):
                for old in self.profile.glob(".codex/sessions/**/*.jsonl"):
                    old.unlink()
                rollout(self.profile, LOCKED_CODEX, **options)
                code, out = self.check("codex")
                self.assertEqual(code, 1, out)
                self.assertIn(reason, out)

    def test_a_codex_record_is_checked_for_project_configuration_where_it_ran(self):
        review = self.clone / "review"
        (review / ".codex").mkdir(parents=True)
        (review / ".codex/config.toml").write_text("[features]\nconnectors = true\n")
        rollout(self.profile, LOCKED_CODEX, cwd=review)
        code, out = self.check("codex")
        self.assertEqual(code, 1, out)
        self.assertIn(f"{review}/.codex/config.toml sets features connectors", out)

    def test_a_missing_subagent_fails_only_when_asked_for(self):
        transcript(self.profile)
        self.assertEqual(self.check("claude-code")[0], 0)
        code, out = self.check("claude-code", "--subagent", "codebase-scout")
        self.assertEqual(code, 1, out)
        self.assertIn("no codebase-scout subagent is recorded", out)

    def test_only_records_started_since_count_and_one_is_needed(self):
        code, out = self.check("codex")
        self.assertEqual(code, 1, out)
        self.assertIn("no codex session record", out)
        rollout(
            self.profile,
            [("google-drive:google-docs", "r2/x/SKILL.md")],
            when="2026-12-28T09:00:00.000Z",
            name="rollout-old.jsonl",
        )
        self.assertEqual(self.check("codex")[0], 1)
        rollout(self.profile, LOCKED_CODEX)
        code, out = self.check("codex")
        self.assertEqual(code, 0, out)
        self.assertNotIn("rollout-old", out)

    def test_a_refusing_launch_check_fails(self):
        self.launch.side_effect = lambda report, *_: report.result(False, "launch check: refused")
        rollout(self.profile, LOCKED_CODEX)
        code, out = self.check("codex")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL launch check", out)

    def test_usage_errors_exit_2(self):
        self.assertEqual(
            self.run_main(
                "check",
                "--clone",
                str(self.clone),
                "--client",
                "codex",
                "--since",
                "yesterday",
                "--skills",
                "alpha",
            )[0],
            2,
        )
        self.assertEqual(
            self.run_main(
                "check",
                "--clone",
                str(self.clone),
                "--client",
                "antigravity",
                "--since",
                SINCE,
                "--skills",
                "alpha",
            )[0],
            2,
        )


class LaunchCheckTests(unittest.TestCase):
    def test_the_launch_check_is_install_workflows(self):
        report = certify_sessions.Report()
        refused = install_workflow.Refused("the codex profile is not as installed")
        with (
            mock.patch.object(install_workflow, "Clone"),
            mock.patch.object(install_workflow, "read_state", return_value={"commit": "c"}),
            mock.patch.object(
                install_workflow, "check_skill_directory", side_effect=refused
            ) as checked,
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            certify_sessions.report_launch_check(report, Path("/clone"), "codex", LOCKED)
        self.assertTrue(report.failed)
        self.assertEqual(checked.call_args.args[1:], ("codex", {"commit": "c", "skills": LOCKED}))
        self.assertIn(
            "FAIL launch check for codex: the codex profile is not as installed", out.getvalue()
        )


FAKE_CODEX = textwrap.dedent(
    """\
    #!{python}
    import json, os, sys, time
    from pathlib import Path
    home = Path(os.environ["CODEX_HOME"])
    log = Path(os.environ["FAKE_LOG"])
    with log.open("a") as stream:
        stream.write(json.dumps([sys.argv[1], os.environ["HOME"], str(home), os.getcwd()]) + "\\n")
    if sys.argv[1] != "exec":
        sys.exit(0)
    mode = os.environ["FAKE_MODE"]
    config = (home / "config.toml").read_text() if (home / "config.toml").exists() else ""
    switched = all(key + " = false" in config for key in ("apps", "plugins", "remote_plugin"))
    cached = (home / "plugins/cache").is_dir() and any((home / "plugins/cache").iterdir())
    count_file = home / "fake-control-runs"
    controls = int(count_file.read_text()) if count_file.exists() else 0
    if not switched:
        controls += 1
        count_file.write_text(str(controls))
    offer = mode in ("always",) or (not switched and (
        mode in ("honour", "cached", "apps-only", "empty-cache") or (mode == "second" and controls >= 2)))
    skills = ["- `r0` = `{{}}/skills/.system`".format(home), "- imagegen: (file: r0/imagegen/SKILL.md)"]
    tools = {{}}
    if offer:
        if mode != "empty-cache":
            (home / "plugins/cache/openai-curated-remote/google-drive").mkdir(parents=True, exist_ok=True)
        if mode != "apps-only":
            skills.append("- google-drive:google-docs: (file: {{}}/plugins/cache/x/SKILL.md)".format(home))
        tools["mcp__codex_apps__google_drive"] = ""
    elif mode == "cached" and cached:
        # Round 4 (E5): the switches remove app tools, but cached plugins still load.
        skills.append("- google-drive:google-docs: (file: {{}}/plugins/cache/x/SKILL.md)".format(home))
    text = "<skills_instructions>\\n" + "\\n".join(skills) + "\\n</skills_instructions>"
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    entries = [
        {{"type": "session_meta", "payload": {{"timestamp": stamp}}}},
        {{"type": "response_item", "payload": {{"content": [{{"text": text}}]}}}},
        {{"type": "world_state", "payload": {{"state": {{"tools": tools}}}}}},
    ]
    sessions = home / "sessions/2026/12/28"
    sessions.mkdir(parents=True, exist_ok=True)
    count = len(list(sessions.iterdir()))
    (sessions / "rollout-{{}}.jsonl".format(count)).write_text("".join(json.dumps(e) + "\\n" for e in entries))
    print("OK")
    """
)


class ProbeTests(Captured):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.codex = self.base / "codex"
        self.codex.write_text(FAKE_CODEX.format(python=sys.executable), encoding="utf-8")
        self.codex.chmod(self.codex.stat().st_mode | stat.S_IXUSR)
        self.log = self.base / "log.jsonl"
        self.directory = self.base / "probe"

    def probe(self, mode):
        with mock.patch.dict(os.environ, {"FAKE_LOG": str(self.log), "FAKE_MODE": mode}):
            return self.run_main(
                "codex-probe", "--codex", str(self.codex), "--directory", str(self.directory)
            )

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_switches_that_work_pass_all_three_runs(self):
        code, out = self.probe("honour")
        self.assertEqual(code, 0, out)
        for line in ("PASS run A ", "PASS control B1 ", "PASS run C "):
            self.assertRegex(out, rf"(?m)^{line}")
        calls = self.calls()
        self.assertEqual([call[0] for call in calls], ["login", "exec", "exec", "exec", "logout"])
        home = self.directory / "home"
        for _, home_seen, codex_home, cwd in calls:
            self.assertEqual(
                (home_seen, codex_home, cwd),
                (str(home), str(home / ".codex"), str(self.directory / "workspace")),
            )
        self.assertEqual((home / ".codex/config.toml").read_text(), install_workflow.CODEX_CONFIG)

    def test_switches_that_do_not_work_fail_runs_a_and_c(self):
        code, out = self.probe("always")
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"(?m)^FAIL run A ")
        self.assertRegex(out, r"(?m)^PASS control B1 ")
        self.assertRegex(out, r"(?m)^FAIL run C ")
        self.assertEqual(self.calls()[-1][0], "logout")

    def test_cached_plugins_that_still_load_fail_run_c_only(self):
        code, out = self.probe("cached")
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"(?m)^PASS run A ")
        self.assertRegex(out, r"(?m)^PASS control B1 ")
        self.assertRegex(out, r"(?m)^FAIL run C .*plugin skill google-drive:google-docs")
        self.assertNotRegex(out, r"(?m)^FAIL run C .*app tool")
        self.assertEqual(self.calls()[-1][0], "logout")

    def test_a_profile_without_the_plugins_switch_is_not_switched(self):
        config = install_workflow.CODEX_CONFIG
        self.assertIn("plugins = false\n", config)
        self.assertEqual(
            config, "[features]\napps = false\nplugins = false\nremote_plugin = false\n"
        )

    def test_an_inconclusive_control_fails_and_skips_run_c(self):
        for mode, missing in (
            ("never", "no plugin skill, no app tool, an empty plugins/cache"),
            ("apps-only", "no plugin skill"),
            ("empty-cache", "an empty plugins/cache"),
        ):
            with self.subTest(mode):
                code, out = self.probe(mode)
                self.assertEqual(code, 1, out)
                self.assertIn(f"FAIL control inconclusive after B1 to B3 ({missing})", out)
                self.assertIn("FAIL run C not run", out)
                calls = [call[0] for call in self.calls()]
                self.assertEqual(calls, ["login", "exec", "exec", "exec", "exec", "logout"])
                self.log.unlink()
                shutil.rmtree(self.directory)

    def test_the_control_stops_at_the_first_conclusive_run(self):
        code, out = self.probe("second")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"(?m)^PASS control B2 ")
        self.assertEqual(
            [c[0] for c in self.calls()], ["login", "exec", "exec", "exec", "exec", "logout"]
        )

    def test_it_signs_out_after_a_failed_login_or_a_crash(self):
        calls = []

        def failing_login(command, **kwargs):
            calls.append(command[1])
            return subprocess.CompletedProcess(command, 1 if command[1] == "login" else 0)

        code, _ = self.run_main(
            "codex-probe", "--codex", "codex", "--directory", str(self.directory), run=failing_login
        )
        self.assertEqual((code, calls), (1, ["login", "logout"]))
        calls.clear()
        shutil.rmtree(self.directory)

        def crashing(command, **kwargs):
            calls.append(command[1])
            if command[1] == "exec":
                raise KeyboardInterrupt
            return subprocess.CompletedProcess(command, 0)

        with self.assertRaises(KeyboardInterrupt), contextlib.redirect_stdout(io.StringIO()):
            certify_sessions.main(
                ["codex-probe", "--codex", "codex", "--directory", str(self.directory)],
                run=crashing,
            )
        self.assertEqual(calls, ["login", "exec", "logout"])

    def test_an_existing_directory_is_refused(self):
        self.directory.mkdir()
        code, out = self.probe("honour")
        self.assertEqual(code, 1, out)
        self.assertFalse(self.log.exists())


class SentinelTests(Captured):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        patched = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patched.start()
        self.addCleanup(patched.stop)

    def test_add_writes_five_files_and_refuses_when_one_exists(self):
        code, out = self.run_main("sentinels", "add")
        self.assertEqual(code, 0, out)
        files = sorted(p for p in self.home.rglob("*") if p.is_file())
        self.assertEqual(len(files), 5)
        self.assertTrue(all("zz-sentinel" in p.read_text() for p in files))
        code, out = self.run_main("sentinels", "add")
        self.assertEqual(code, 1, out)

    def test_remove_keeps_a_changed_file(self):
        self.run_main("sentinels", "add")
        changed = self.home / ".claude/CLAUDE.md"
        changed.write_text("my own instructions\n")
        code, out = self.run_main("sentinels", "remove")
        self.assertEqual(code, 1, out)
        self.assertEqual(changed.read_text(), "my own instructions\n")
        self.assertEqual([p for p in self.home.rglob("*") if p.is_file()], [changed])
        self.assertFalse((self.home / ".claude/skills/zz-sentinel-claude-skill").exists())
        self.assertFalse((self.home / ".agents/skills/zz-sentinel-agents-skill").exists())


if __name__ == "__main__":
    unittest.main()
