"""Tests for .github/workflows/static-checks.yml, its caller and the ownership files."""

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lint_workflows  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "static-checks.yml"
PLACEHOLDER = "0" * 40
JOBS = {
    "unicode": "static-checks-unicode",
    "pins": "static-checks-pins",
    "zizmor": "static-checks-zizmor",
    "dco": "static-checks-dco",
}


def hub_sha(text: str) -> str:
    match = re.search(r'^\s*HUB_SCRIPTS_SHA:\s*"?([^"\s#]*)"?', text, re.M)
    if not match:
        raise AssertionError("HUB_SCRIPTS_SHA not found")
    return match.group(1)


def hub_sha_problem(value: str, root: Path = ROOT) -> str | None:
    """None when `value` is the placeholder or a 40-hex SHA that is an ancestor of HEAD."""
    if value == PLACEHOLDER:
        return None
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        return "not a 40-hex SHA"
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", value, "HEAD"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    return None if result.returncode == 0 else "not an ancestor of HEAD"


def run_blocks(text: str) -> list[tuple[str, str]]:
    """Return (step name, run script) for every `run:` step."""
    blocks: list[tuple[str, str]] = []
    lines = text.splitlines()
    name = ""
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(("- name:", "name:")) and "run:" not in stripped:
            name = stripped.split(":", 1)[1].strip()
        match = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", line)
        if not match:
            continue
        indent, rest = len(match.group(1)), match.group(2)
        if rest in {"|", ">", "|-", ">-"}:
            body = []
            for follow in lines[i + 1 :]:
                if follow.strip() and len(follow) - len(follow.lstrip()) <= indent:
                    break
                body.append(follow.strip())
            blocks.append((name, "\n".join(body)))
        else:
            blocks.append((name, rest))
    return blocks


class StaticWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_hub_scripts_sha_is_the_placeholder_or_a_reachable_commit(self) -> None:
        self.assertIsNone(hub_sha_problem(hub_sha(self.text)), hub_sha(self.text))

    def test_hub_sha_rule_rejects_other_values(self) -> None:
        self.assertIsNone(hub_sha_problem(PLACEHOLDER))
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
        self.assertIsNone(hub_sha_problem(head))
        for bad in ("", "main", "abc123", "g" * 40, "1" * 40, head.upper()):
            with self.subTest(bad):
                self.assertIsNotNone(hub_sha_problem(bad))

    def test_placeholder_guard_step_fails_closed_in_every_job(self) -> None:
        guards = [(n, s) for n, s in run_blocks(self.text) if "HUB_SCRIPTS_SHA" in s]
        self.assertEqual(len(guards), len(JOBS))
        for name, script in guards:
            with self.subTest(name):
                env = {**os.environ, "HUB_SCRIPTS_SHA": hub_sha(self.text)}
                env["HUB_SCRIPTS_SHA"] = PLACEHOLDER
                result = subprocess.run(
                    ["bash", "-c", script], capture_output=True, text=True, env=env
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("FAIL hub-scripts: HUB_SCRIPTS_SHA not set", result.stdout)
                env["HUB_SCRIPTS_SHA"] = "1" * 40
                ok = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
                self.assertEqual(ok.returncode, 0)

    def test_guard_is_the_first_step_of_each_job(self) -> None:
        for job in JOBS:
            block = self.text.split(f"\n  {job}:\n", 1)[1]
            first_step = block.split("    steps:\n", 1)[1].split("\n      - name:", 1)[0]
            self.assertIn("HUB_SCRIPTS_SHA", first_step, job)

    def test_job_names_are_the_check_names(self) -> None:
        for job, name in JOBS.items():
            self.assertRegex(self.text, rf"\n  {job}:\n    name: {name}\n")

    def test_triggers_permissions_and_checkouts(self) -> None:
        self.assertRegex(self.text, r"(?m)^on:\n  pull_request:\n  workflow_call:\n")
        self.assertRegex(self.text, r"(?m)^permissions: \{\}$")
        self.assertEqual(lint_workflows.lint_text(self.text, str(WORKFLOW)), [])
        self.assertEqual(self.text.count("fetch-depth: 0"), len(JOBS))
        self.assertEqual(self.text.count("path: pr\n"), len(JOBS))
        self.assertEqual(self.text.count("path: hub\n"), len(JOBS))
        self.assertEqual(
            self.text.count("ref: ${{ github.event.pull_request.head.sha }}"), len(JOBS)
        )

    def test_no_step_executes_a_file_from_the_pr_checkout(self) -> None:
        scripts = [s for _, s in run_blocks(self.text) if "HUB_SCRIPTS_SHA" not in s]
        self.assertTrue(scripts)
        for script in scripts:
            for line in script.splitlines():
                if "python3" in line or "pip install" in line:
                    self.assertIn("hub/templates/github/", line)
                    self.assertNotRegex(line, r"(?<![./\w])pr/")
            self.assertNotRegex(script, r"(^|\s)(\./|bash |sh |source |\. )(?!\S*hub/)\S*pr/")
        self.assertNotIn("${{ github.event.pull_request.title", self.text)
        for _, script in run_blocks(self.text):
            self.assertNotIn("${{", script, "expressions must reach scripts through env")

    def test_zizmor_requirements_come_from_the_hub_checkout(self) -> None:
        install = [s for _, s in run_blocks(self.text) if "pip install" in s]
        self.assertEqual(len(install), 1)
        self.assertIn("--require-hashes", install[0])
        self.assertIn("--only-binary :all:", install[0])
        self.assertIn("-r hub/templates/github/requirements-static.txt", install[0])
        requirements = (ROOT / "templates/github/requirements-static.txt").read_text(
            encoding="utf-8"
        )
        pinned = re.search(r"^zizmor==(\d+)\.(\d+)\.(\d+) ", requirements, re.M)
        self.assertIsNotNone(pinned)
        self.assertGreaterEqual(tuple(map(int, pinned.groups())), (1, 25, 0))
        self.assertGreater(len(re.findall(r"--hash=sha256:[0-9a-f]{64}", requirements)), 0)

    def test_dco_job_reads_maintainers_from_the_base_sha(self) -> None:
        self.assertIn('git show "$BASE_SHA:.github/MAINTAINERS"', self.text)
        self.assertIn("github.event.pull_request.user.login", self.text)
        self.assertIn("git rev-list --merges", self.text)


class CallerAndOwnershipTest(unittest.TestCase):
    def test_fallback_caller_pins_the_hub_workflow_by_full_sha(self) -> None:
        path = ROOT / "templates/github/callers/static-checks.yml"
        text = path.read_text(encoding="utf-8")
        self.assertEqual(lint_workflows.lint_text(text, str(path)), [])
        self.assertRegex(
            text, r"uses: samata-ml/workflow/\.github/workflows/static-checks\.yml@" + PLACEHOLDER
        )
        self.assertRegex(text, r"\n  hub:\n")

    def evidence(self, relative: str) -> dict:
        return json.loads((ROOT / relative).read_text(encoding="utf-8"))

    def test_evidence_lists(self) -> None:
        names = list(JOBS.values())
        hub = self.evidence(".github/pr-evidence.json")
        self.assertEqual(hub, self.evidence("templates/github/pr-evidence.json"))
        self.assertEqual(hub["version"], 1)
        self.assertEqual(hub["required_checks"], ["verify", *names])
        fallback = self.evidence("templates/github/pr-evidence.fallback.json")
        self.assertEqual(fallback["required_checks"], ["verify", *(f"hub / {n}" for n in names)])

    def test_codeowners_covers_the_check_surface(self) -> None:
        for relative in (".github/CODEOWNERS", "templates/github/CODEOWNERS"):
            text = (ROOT / relative).read_text(encoding="utf-8")
            patterns = {
                l.split()[0] for l in text.splitlines() if l.strip() and not l.startswith("#")
            }
            for required in (
                "/.github/",
                "/AGENTS.md",
                "/CLAUDE.md",
                "/.mcp.json",
                "/.claude/",
                "/.codex/",
                "/.gemini/",
                "/package.json",
                "/package-lock.json",
                "/.githooks/",
                "/templates/",
                "/global-skills/",
                "/scripts/",
                "test_*.py",
                "*.test.*",
                "tests/",
                "test/",
            ):
                self.assertIn(required, patterns, f"{relative}: {required}")

    def test_hub_maintainers_is_well_formed_and_template_is_a_placeholder(self) -> None:
        import dco_check

        hub = (ROOT / ".github/MAINTAINERS").read_text(encoding="utf-8")
        self.assertIn("alexduncan", dco_check.parse_maintainers(hub))
        template = (ROOT / "templates/github/MAINTAINERS").read_text(encoding="utf-8").splitlines()
        self.assertTrue(any(line.startswith("# TODO(maintainer):") for line in template))
        self.assertFalse([line for line in template if line.strip() and not line.startswith("#")])


if __name__ == "__main__":
    unittest.main()
