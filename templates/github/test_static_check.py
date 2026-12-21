"""Tests for static_check.py: hidden Unicode, immutable pins and zizmor."""

import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixture_repo import Repo, run_script  # noqa: E402

SHA = "a" * 40
CLEAN_WORKFLOW = (
    "name: x\non: pull_request\npermissions: {}\njobs:\n  j:\n    runs-on: ubuntu-24.04\n"
    f"    steps:\n      - uses: actions/checkout@{SHA}\n"
)


class FixtureCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.addCleanup(self.repo.cleanup)
        self.repo.commit({"README.md": "base\n"}, "base")
        self.base = self.repo.sha()
        self.repo.branch("pr")

    def head(self, files: dict) -> str:
        self.repo.commit(files, "pr change")
        return self.repo.sha()

    def run_check(self, command: str, head: str, *extra: str, base: str | None = None):
        return run_script(
            "static_check.py",
            self.repo,
            command,
            "--base",
            base or self.base,
            "--head",
            head,
            *extra,
        )


class UnicodeTest(FixtureCase):
    CLASSES = {
        "control": "\x07",
        "bidi override": "\u202e",
        "bidi isolate": "\u2066",
        "zero width space": "\u200b",
        "zero width joiner": "\u200d",
        "word joiner": "\u2060",
        "bom": "\ufeff",
        "tag character": "\U000e0041",
        "variation selector": "\ufe0f",
        "variation selector supplement": "\U000e0100",
    }

    def test_each_class_fails_in_added_code_lines(self) -> None:
        for label, char in self.CLASSES.items():
            with self.subTest(label):
                self.repo.checkout("pr")
                self.repo.git("reset", "-q", "--hard", self.base)
                head = self.head({"code.py": f"print('a{char}b')\n"})
                result = self.run_check("unicode", head)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(f"U+{ord(char):04X}", result.stdout)
                self.assertIn("code.py", result.stdout)
                self.assertIn("RESULT: FAIL", result.stdout)

    def test_joiner_and_variation_selector_pass_only_in_markdown(self) -> None:
        text = "family \U0001f468\u200d\U0001f469 heart \u2764\ufe0f\n"
        head = self.head({"notes.md": text})
        self.assertEqual(self.run_check("unicode", head).returncode, 0)
        self.repo.git("reset", "-q", "--hard", self.base)
        head = self.head({"notes.txt": text})
        result = self.run_check("unicode", head)
        self.assertEqual(result.returncode, 1)
        self.assertIn("U+200D", result.stdout)

    def test_other_format_characters_still_fail_in_markdown(self) -> None:
        head = self.head({"notes.md": "a\u200bb\n"})
        self.assertEqual(self.run_check("unicode", head).returncode, 1)

    def test_unchanged_lines_are_ignored(self) -> None:
        self.repo.checkout("main")
        self.repo.commit({"old.py": "x = '\u202e'\n"}, "bad line already on base")
        base = self.repo.sha()
        self.repo.branch("pr2")
        head = self.head({"old.py": "x = '\u202e'\ny = 1\n"})
        result = self.run_check("unicode", head, base=base)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_binary_and_invalid_utf8_files_are_skipped(self) -> None:
        head = self.head({"blob.bin": b"a\x00\xe2\x80\xaeb", "latin.txt": b"caf\xe9\n"})
        result = self.run_check("unicode", head)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("SKIP 'blob.bin'", result.stdout)
        self.assertIn("SKIP 'latin.txt'", result.stdout)

    def test_bidi_override_in_a_path_name_fails_even_in_markdown(self) -> None:
        head = self.head({"doc\u202egnp.md": "clean\n"})
        result = self.run_check("unicode", head)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("path name contains U+202E", result.stdout)

    def test_only_the_pr_changes_are_reported(self) -> None:
        self.repo.checkout("main")
        self.repo.commit(
            {"later.py": "x = '\u202e'\n"}, "base branch adds a bad line after the PR branched"
        )
        self.repo.checkout("pr")
        head = self.head({"mine.py": "x = 1\n"})
        main_tip = self.repo.sha("main")
        result = self.run_check("unicode", head, base=main_tip)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_missing_object_is_an_input_error(self) -> None:
        result = self.run_check("unicode", "f" * 40)
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing", result.stderr)


class PinsTest(FixtureCase):
    def pins(self, text: str, path: str = ".github/workflows/ci.yml"):
        head = self.head({path: text})
        return self.run_check("pins", head)

    def test_rejects_tag_pinned_action(self) -> None:
        result = self.pins(CLEAN_WORKFLOW.replace(SHA, "v4"))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("actions/checkout@v4", result.stdout)

    def test_rejects_branch_pinned_reusable_workflow(self) -> None:
        text = (
            "name: x\non: pull_request\njobs:\n  j:\n    uses: o/r/.github/workflows/w.yml@main\n"
        )
        self.assertEqual(self.pins(text).returncode, 1)

    def test_rejects_tag_only_image(self) -> None:
        text = CLEAN_WORKFLOW.replace(
            "    steps:", "    container:\n      image: node:22\n    steps:"
        )
        result = self.pins(text)
        self.assertEqual(result.returncode, 1)
        self.assertIn("image: node:22", result.stdout)

    def test_rejects_action_yml_with_unpinned_use(self) -> None:
        text = "name: a\nruns:\n  using: composite\n  steps:\n    - uses: actions/cache@v4\n"
        self.assertEqual(self.pins(text, "tools/action.yml").returncode, 1)

    def test_passes_local_sha_and_digest(self) -> None:
        text = (
            CLEAN_WORKFLOW
            + "      - uses: ./.github/actions/local\n"
            + "      - uses: docker://alpine@sha256:"
            + "b" * 64
            + "\n"
            + "    container:\n      image: alpine@sha256:"
            + "c" * 64
            + "\n"
        )
        result = self.pins(text)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_ignores_unchanged_and_deleted_workflows(self) -> None:
        self.repo.checkout("main")
        self.repo.commit({".github/workflows/old.yml": CLEAN_WORKFLOW.replace(SHA, "v1")}, "old")
        base = self.repo.sha()
        self.repo.branch("pr2")
        head = self.head({"other.txt": "x\n"})
        self.assertEqual(self.run_check("pins", head, base=base).returncode, 0)
        self.repo.git("reset", "-q", "--hard", base)
        head = self.head({".github/workflows/old.yml": None})
        self.assertEqual(self.run_check("pins", head, base=base).returncode, 0)

    def test_only_the_pr_changes_are_reported(self) -> None:
        self.repo.checkout("main")
        self.repo.commit(
            {".github/workflows/later.yml": CLEAN_WORKFLOW.replace(SHA, "v1")}, "base later"
        )
        self.repo.checkout("pr")
        head = self.head({"mine.txt": "x\n"})
        result = self.run_check("pins", head, base=self.repo.sha("main"))
        self.assertEqual(result.returncode, 0, result.stdout)


class ZizmorTest(FixtureCase):
    def fake(self, body: str) -> str:
        self.fakes = getattr(self, "fakes", 0) + 1
        if not hasattr(self, "scratch"):
            self.scratch = tempfile.TemporaryDirectory(prefix="fake-zizmor-")
            self.addCleanup(self.scratch.cleanup)
        directory = Path(self.scratch.name)
        script = directory / f"fake-zizmor-{self.fakes}.py"
        self.log = directory / "args.txt"
        script.write_text(
            "#!/usr/bin/env python3\nimport sys, time\n"
            f"open({str(self.log)!r}, 'a').write(repr(sys.argv[1:]) + '\\n')\n" + body,
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        return str(script)

    def workflow_head(self, extra: dict | None = None) -> str:
        files = {".github/workflows/ci.yml": CLEAN_WORKFLOW, "docs.md": "x\n"}
        files.update(extra or {})
        return self.head(files)

    def test_clean_exit_passes(self) -> None:
        result = self.run_check(
            "zizmor", self.workflow_head(), "--zizmor", self.fake("sys.exit(0)\n")
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_findings_crash_timeout_and_missing_executable_fail(self) -> None:
        head = self.workflow_head()
        cases = {
            "findings": (self.fake("print('finding'); sys.exit(13)\n"), []),
            "crash": (self.fake("raise RuntimeError('boom')\n"), []),
            "timeout": (self.fake("time.sleep(30)\n"), ["--timeout", "1"]),
            "missing": (str(self.repo.path.parent / "no-such-zizmor"), []),
        }
        for label, (exe, extra) in cases.items():
            with self.subTest(label):
                result = self.run_check("zizmor", head, "--zizmor", exe, *extra)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("FAIL zizmor", result.stdout)

    def test_arguments_disable_config_and_ignores_and_name_only_changed_workflows(self) -> None:
        exe = self.fake("sys.exit(0)\n")
        head = self.workflow_head(
            {
                "zizmor.yml": "rules: {}\n",
                ".github/zizmor.yml": "rules: {}\n",
                ".github/workflows/other.yml": CLEAN_WORKFLOW.replace(
                    "steps:", "steps:  # zizmor: ignore[template-injection]"
                ),
                "pkg/action.yaml": "name: a\nruns:\n  using: composite\n  steps: []\n",
            }
        )
        result = self.run_check("zizmor", head, "--zizmor", exe)
        self.assertEqual(result.returncode, 0, result.stdout)
        args = eval(self.log.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(args[:3], ["--offline", "--no-config", "--no-ignores"])
        self.assertEqual(
            sorted(args[3:]),
            [".github/workflows/ci.yml", ".github/workflows/other.yml", "pkg/action.yaml"],
        )

    def test_no_workflow_change_never_starts_zizmor(self) -> None:
        exe = self.fake("sys.exit(1)\n")
        head = self.head({"notes.md": "x\n"})
        result = self.run_check("zizmor", head, "--zizmor", exe)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("PASS zizmor: no workflow files changed", result.stdout)
        self.assertFalse(self.log.exists())


class CliContractTest(FixtureCase):
    def test_help_and_invalid_input(self) -> None:
        for args in (["--help"], ["unicode", "--help"]):
            result = run_script("static_check.py", self.repo, *args)
            self.assertEqual(result.returncode, 0)
            self.assertIn("usage:", result.stdout)
        self.assertEqual(run_script("static_check.py", self.repo).returncode, 2)
        self.assertEqual(run_script("static_check.py", self.repo, "unknown").returncode, 2)
        self.assertEqual(
            run_script("static_check.py", self.repo, "unicode", "--base", self.base).returncode, 2
        )

    def test_valid_invocation_prints_one_result_line(self) -> None:
        head = self.head({"a.py": "x = 1\n"})
        result = run_script(
            "static_check.py", self.repo, "unicode", "--base", self.base, "--head", head
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.count("RESULT:"), 1)
        self.assertTrue(result.stdout.strip().endswith("RESULT: PASS"))


if __name__ == "__main__":
    unittest.main()
